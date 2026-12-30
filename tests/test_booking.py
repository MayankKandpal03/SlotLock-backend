import asyncio
import os
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import UUID, uuid4

from redis.asyncio import Redis
from redis.exceptions import TimeoutError as RedisTimeout
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import AsyncSessionLocal, engine, settings
from app.main import app
from app.model import Booking, HoldReceipt, IdempotencyKey
from app.service import booking
from app.service.idempotency import lock_key
from app.worker import purge_expired_holds

from .support import POLICY, BookingCase, auth


async def wait_for_blocked_request(db):
    blocked = text(
        "SELECT 1 FROM pg_locks WHERE NOT granted "
        "AND pg_backend_pid() = ANY(pg_blocking_pids(pid))"
    )
    async with asyncio.timeout(3):
        while not await db.scalar(blocked):
            await asyncio.sleep(0.01)


class Bookings(BookingCase):
    async def test_full_customer_flow_and_frozen_price(self):
        slots = await self.grid()
        self.assertEqual([s["price_paise"] for s in slots], [10001, 15002, 10001])
        self.assertEqual([s["status"] for s in slots], ["FREE"] * 3)
        receipt = await self.hold()
        self.assertEqual((await self.grid())[1]["status"], "HELD")
        policy = await self.publish(
            POLICY.replace("10001", "20000").replace("refund_pct: 100", "refund_pct: 0")
        )
        self.assertEqual(policy.status_code, 201)
        key = uuid4().hex
        result = await self.confirm(receipt, key=key)
        self.assertEqual(result.status_code, 201)
        snapshot = result.json()
        self.assertEqual(snapshot["price_paise"], 15002)
        self.assertEqual(snapshot["rule_version"], 1)
        self.assertEqual(snapshot["user_id"], self.user_id)
        self.assertEqual(snapshot["status"], "CONFIRMED")
        self.assertEqual((await self.grid())[1]["status"], "BOOKED")
        self.assertEqual((await self.confirm(receipt)).status_code, 409)
        self.assertEqual((await self.confirm(uuid4().hex, key=key)).status_code, 422)
        bid = snapshot["id"]
        self.assertEqual((await self.cancel(bid, key=key)).status_code, 422)
        retry_key = uuid4().hex
        cancelled = await self.cancel(bid, key=retry_key)
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.json()["refund_paise"], 15002)
        self.assertEqual(
            (await self.cancel(bid, key=retry_key)).json(), cancelled.json()
        )
        self.assertEqual((await self.confirm(receipt, key=key)).json(), snapshot)
        detail = await self.client.get(f"/bookings/{bid}", headers=auth(self.customer))
        self.assertEqual(detail.json(), cancelled.json())
        self.assertEqual((await self.grid())[1]["status"], "FREE")
        new_booking = await self.confirm(await self.hold())
        self.assertEqual(new_booking.json()["price_paise"], 30000)
        self.assertEqual(new_booking.json()["rule_version"], 2)

    async def test_hold_release_ownership_and_stale_cleanup(self):
        first = await self.hold()
        duplicate = await self.client.post(
            "/holds", headers=auth(self.customer), json=self.slot
        )
        self.assertEqual(duplicate.status_code, 409)
        path = "/holds/" + first
        self.assertEqual(
            (await self.client.delete(path, headers=auth(self.owner))).status_code, 403
        )
        self.assertEqual(
            (await self.client.delete(path, headers=auth(self.customer))).status_code,
            204,
        )
        self.assertEqual((await self.confirm(first)).status_code, 410)
        second = await self.hold()
        stale = await self.client.delete(path, headers=auth(self.customer))
        self.assertEqual(stale.status_code, 410)
        self.assertEqual((await self.grid())[1]["status"], "HELD")
        self.assertEqual((await self.confirm(second)).status_code, 201)
        booked = await self.client.post(
            "/holds", headers=auth(self.customer), json=self.slot
        )
        self.assertEqual(booked.status_code, 409)

    async def test_assisted_channels_and_revocation(self):
        await self.invite()
        payload = {"customer_name": "Walk In", "customer_phone": "+919000000000"}
        keys = []
        for channel in ("call", "whatsapp", "walkin"):
            receipt = await self.hold()
            key = uuid4().hex
            response = await self.confirm(receipt, channel=channel, **payload, key=key)
            self.assertEqual(response.status_code, 201)
            self.assertIsNone(response.json()["user_id"])
            self.assertEqual(response.json()["created_by"], self.user_id)
            self.assertEqual(response.json()["channel"], channel)
            bid = response.json()["id"]
            self.assertEqual(
                (await self.cancel(bid, token=self.owner)).status_code, 200
            )
            keys.append((receipt, key, channel, bid))
        pending = await self.hold()
        response = await self.client.delete(
            f"{self.venue}/staff/{self.user_id}", headers=auth(self.owner)
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual((await self.confirm(pending)).status_code, 403)
        self.assertEqual(
            (await self.confirm(pending, channel="call", **payload)).status_code, 403
        )
        for receipt, key, channel, bid in keys:
            self.assertEqual(
                (
                    await self.confirm(receipt, key=key, channel=channel, **payload)
                ).status_code,
                404,
            )
            self.assertEqual(
                (await self.confirm(receipt, channel=channel, **payload)).status_code,
                410,
            )
            self.assertEqual(
                (
                    await self.client.get(
                        f"/bookings/{bid}", headers=auth(self.customer)
                    )
                ).status_code,
                404,
            )

    async def test_revoked_staff_cannot_cancel_after_waiting_for_booking(self):
        await self.invite()
        customer, _ = await self.account()
        bid = (await self.confirm(await self.hold(customer), customer)).json()["id"]
        key = uuid4().hex
        async with asyncio.TaskGroup() as tasks, AsyncSessionLocal.begin() as db:
            await db.get(Booking, bid, with_for_update=True)
            pending = tasks.create_task(self.cancel(bid, key=key))
            await wait_for_blocked_request(db)
            removed = await self.client.delete(
                f"{self.venue}/staff/{self.user_id}", headers=auth(self.owner)
            )
            self.assertEqual(removed.status_code, 204)
        self.assertEqual(pending.result().status_code, 404)
        async with AsyncSessionLocal() as db:
            row = await db.get(Booking, bid)
            self.assertEqual(row.status, "CONFIRMED")
            self.assertIsNone(row.refund_paise)
            self.assertIsNone(await db.get(IdempotencyKey, (self.user_id, key)))

    async def test_removal_waits_for_authorized_cancellation_without_deadlock(self):
        await self.invite()
        customer, _ = await self.account()
        bid = (await self.confirm(await self.hold(customer), customer)).json()["id"]
        save = booking.save_result

        async def revoke_before_save(db, *args):
            async with asyncio.TaskGroup() as tasks:
                removed = tasks.create_task(
                    self.client.delete(
                        f"{self.venue}/staff/{self.user_id}", headers=auth(self.owner)
                    )
                )
                await wait_for_blocked_request(db)
                await save(db, *args)
            self.assertEqual(removed.result().status_code, 204)

        key = uuid4().hex
        with patch.object(booking, "save_result", revoke_before_save):
            self.assertEqual((await self.cancel(bid, key=key)).status_code, 200)
        self.assertEqual((await self.cancel(bid, key=key)).status_code, 404)

    async def test_promotion_does_not_lose_personal_hold(self):
        receipt = await self.hold()
        self.venue_data["name"] = uuid4().hex
        other = await self.create_venue(self.owner)
        await self.invite(f"/venues/{other}")
        self.assertEqual(
            (
                await self.client.post(
                    "/holds", json=self.slot, headers=auth(self.customer)
                )
            ).status_code,
            403,
        )
        booking = await self.confirm(receipt)
        self.assertEqual(booking.status_code, 201)
        self.assertEqual(booking.json()["user_id"], self.user_id)
        page = await self.client.get(
            "/bookings?mine=true&limit=1", headers=auth(self.customer)
        )
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.json()["items"], [booking.json()])
        self.assertEqual((await self.cancel(booking.json()["id"])).status_code, 200)

    async def test_manager_can_complete_but_not_redirect_personal_hold(self):
        receipt = await self.hold()
        bad = await self.confirm(
            receipt,
            token=self.owner,
            channel="call",
            customer_name="Other",
            customer_phone="9000000000",
        )
        self.assertEqual(bad.status_code, 403)
        result = await self.confirm(receipt, token=self.owner)
        self.assertEqual(result.status_code, 201)
        self.assertEqual(result.json()["user_id"], self.user_id)
        self.assertEqual(result.json()["created_by"], self.owner_id)

    async def test_customer_and_manager_scope_across_venues(self):
        await self.invite()
        staff = self.customer
        customer, customer_id = await self.account()
        outsider, _ = await self.account()
        foreign_owner, _ = await self.account("owner")
        foreign_staff, foreign_id = await self.account()
        other = await self.create_venue(foreign_owner)
        staff_path = f"/venues/{other}/staff"
        invited = await self.client.post(
            staff_path, headers=auth(foreign_owner), json={"user_id": foreign_id}
        )
        self.assertEqual(invited.status_code, 201)
        accepted = await self.client.post(
            staff_path + "/accept", headers=auth(foreign_staff)
        )
        self.assertEqual(accepted.status_code, 200)

        receipt = await self.hold(customer)
        for token in (
            customer,
            outsider,
            staff,
            foreign_staff,
            self.owner,
            foreign_owner,
        ):
            headers = auth(token)
            for path in (
                "/venues",
                self.venue,
                self.grid_path,
                "/me",
                "/auth/sessions",
            ):
                self.assertEqual(
                    (await self.client.get(path, headers=headers)).status_code, 200
                )
            rules = await self.client.get(self.venue + "/rules", headers=headers)
            self.assertEqual(
                rules.status_code, 200 if token in (staff, self.owner) else 403
            )
            if token != self.owner:
                self.assertEqual((await self.publish(token=token)).status_code, 403)
                for suffix, body in (
                    ("/courts", self.court_data),
                    ("/staff", {"user_id": customer_id}),
                ):
                    denied = await self.client.post(
                        self.venue + suffix, headers=headers, json=body
                    )
                    self.assertEqual(denied.status_code, 403)
                denied = await self.client.delete(
                    f"{self.venue}/staff/{self.user_id}", headers=headers
                )
                self.assertEqual(denied.status_code, 403)
            if token in (foreign_owner, foreign_staff):
                denied = await self.client.post(
                    "/holds", json=self.slot, headers=headers
                )
                self.assertEqual(denied.status_code, 403)
            if token != customer:
                denied = await self.client.delete("/holds/" + receipt, headers=headers)
                self.assertEqual(denied.status_code, 403)
            if token in (foreign_owner, foreign_staff, outsider):
                self.assertEqual((await self.confirm(receipt, token)).status_code, 403)

        confirmed = await self.confirm(receipt, staff)
        self.assertEqual(confirmed.status_code, 201)
        personal = await self.client.get(
            "/bookings?mine=true&limit=1", headers=auth(staff)
        )
        self.assertEqual(personal.status_code, 200)
        self.assertEqual(personal.json(), {"items": [], "next_cursor": None})
        self.assertEqual(confirmed.json()["user_id"], customer_id)
        bid = confirmed.json()["id"]
        for token in (
            customer,
            outsider,
            staff,
            foreign_staff,
            self.owner,
            foreign_owner,
        ):
            visible = token in (customer, staff, self.owner)
            detail = await self.client.get(f"/bookings/{bid}", headers=auth(token))
            self.assertEqual(detail.status_code, 200 if visible else 404)
            page = await self.client.get("/bookings", headers=auth(token))
            self.assertEqual(len(page.json()["items"]), int(visible))
            if not visible:
                self.assertEqual((await self.cancel(bid, token)).status_code, 404)
        self.assertEqual((await self.cancel(bid, staff)).status_code, 200)

    async def test_owner_assisted_booking_and_required_key(self):
        receipt = await self.hold(self.owner)
        data = {
            "hold_id": receipt,
            "channel": "walkin",
            "customer_name": "Local player",
            "customer_phone": "9000000000",
        }
        denied = await self.client.post("/confirm", headers=auth(self.owner), json=data)
        self.assertEqual(denied.status_code, 422)
        self.assertEqual((await self.confirm(receipt, self.owner)).status_code, 422)
        response = await self.confirm(token=self.owner, **data)
        self.assertEqual(response.status_code, 201)
        bid = response.json()["id"]
        path = f"/bookings/{bid}/cancel"
        denied = await self.client.post(path, headers=auth(self.owner))
        self.assertEqual(denied.status_code, 422)
        self.assertEqual((await self.cancel(bid, self.owner)).status_code, 200)

    async def test_inaccessible_bookings_and_filters(self):
        stranger, _ = await self.account()
        other_owner, _ = await self.account("owner")
        results = []
        for slot in (await self.grid())[:2]:
            receipt = await self.hold(
                slot={
                    "court_id": self.court,
                    "start": slot["start"],
                    "end": slot["end"],
                }
            )
            results.append((await self.confirm(receipt)).json())
        bid = results[0]["id"]
        for token in (other_owner, stranger):
            detail = await self.client.get(f"/bookings/{bid}", headers=auth(token))
            self.assertEqual(detail.status_code, 404)
            self.assertEqual((await self.cancel(bid, token)).status_code, 404)
            page = await self.client.get("/bookings", headers=auth(token))
            self.assertEqual(page.json()["items"], [])
        query = {
            "venue_id": self.venue_id,
            "court_id": self.court,
            "date": self.date,
            "status": "CONFIRMED",
            "limit": 1,
        }
        page = await self.client.get(
            "/bookings", params=query, headers=auth(self.owner)
        )
        self.assertEqual(page.json()["items"][0]["id"], results[1]["id"])
        second = await self.client.get(
            "/bookings",
            params={**query, "cursor": page.json()["next_cursor"]},
            headers=auth(self.owner),
        )
        self.assertEqual(second.json()["items"][0]["id"], bid)
        self.assertIsNone(second.json()["next_cursor"])
        await self.cancel(bid)
        cancelled = await self.client.get(
            "/bookings?status=CANCELLED", headers=auth(self.customer)
        )
        self.assertEqual([r["id"] for r in cancelled.json()["items"]], [bid])

    async def test_upcoming_is_ordered_before_pagination(self):
        ids = []
        for slot in await self.grid():
            receipt = await self.hold(
                slot=dict(
                    court_id=self.court,
                    start=slot["start"],
                    end=slot["end"],
                )
            )
            ids.append((await self.confirm(receipt)).json()["id"])
        params = {"period": "upcoming", "status": "CONFIRMED", "limit": 1}
        for booking_id in ids:
            result = await self.client.get(
                "/bookings", params=params, headers=auth(self.customer)
            )
            self.assertEqual(result.status_code, 200)
            self.assertEqual([b["id"] for b in result.json()["items"]], [booking_id])
            params["cursor"] = result.json()["next_cursor"]
        self.assertIsNone(params["cursor"])
        past = await self.client.get(
            "/bookings?period=past", headers=auth(self.customer)
        )
        self.assertEqual(past.json()["items"], [])

    async def test_one_personal_hold_across_slots(self):
        slots = await self.grid()
        second = await self.client.post(
            self.venue + "/courts",
            headers=auth(self.owner),
            json={**self.court_data, "name": "Court 2"},
        )
        self.assertEqual(second.status_code, 201)
        other = second.json()["id"]
        attempts = await asyncio.gather(
            *(
                self.client.post(
                    "/holds",
                    headers=auth(self.customer),
                    json={
                        "court_id": court,
                        "start": slot["start"],
                        "end": slot["end"],
                    },
                )
                for court, slot in zip(
                    [self.court, other, self.court], slots, strict=True
                )
            )
        )
        self.assertEqual(sorted(r.status_code for r in attempts), [201, 409, 409])
        slots = await self.grid()
        self.grid_path = f"/courts/{other}/availability?date={self.date}"
        held = [s for s in slots + await self.grid() if s["status"] == "HELD"]
        self.assertEqual(len(held), 1)
        self.assertTrue(held[0]["held_until"])

    async def test_expired_receipt_cannot_displace_replacement_hold(self):
        old = await self.hold()
        async with AsyncSessionLocal.begin() as db:
            await db.execute(
                update(HoldReceipt)
                .where(HoldReceipt.id == UUID(old))
                .values(expires_at=func.clock_timestamp() - timedelta(seconds=1))
            )
        other, _ = await self.account()
        replacement = await self.hold(other)
        self.assertEqual((await self.confirm(old)).status_code, 410)
        self.assertEqual((await self.confirm(replacement, other)).status_code, 201)

    async def test_own_active_holds(self):
        async def active(token):
            result = await self.client.get("/holds", headers=auth(token))
            self.assertEqual(result.status_code, 200)
            return result.json()

        hold = await self.hold()
        self.assertEqual(await active(self.owner), [])
        self.assertEqual((await active(self.customer))[0]["hold_id"], hold)
        await self.confirm(hold)
        self.assertEqual(await active(self.customer), [])

    async def test_ist_midnight(self):
        response = await self.client.post(
            self.venue + "/courts",
            headers=auth(self.owner),
            json={
                **self.court_data,
                "name": "Early",
                "opens_at": "00:00",
                "closes_at": "02:00",
            },
        )
        self.court = response.json()["id"]
        self.grid_path = f"/courts/{self.court}/availability?date={self.date}"
        slot = (await self.grid())[0]
        self.assertEqual(slot["start"], self.date + "T00:00:00+05:30")
        receipt = await self.hold(
            slot={"court_id": self.court, "start": slot["start"], "end": slot["end"]}
        )
        booking = (await self.confirm(receipt)).json()
        self.assertEqual(booking["start"], slot["start"])
        found = await self.client.get(
            "/bookings", headers=auth(self.owner), params={"date": self.date}
        )
        self.assertEqual(found.json()["items"][0]["start"], slot["start"])

    async def test_parallel_holds_and_confirms(self):
        attempts = await asyncio.gather(
            *(
                self.client.post("/holds", headers=auth(self.customer), json=self.slot)
                for _ in range(4)
            )
        )
        self.assertEqual(sorted(r.status_code for r in attempts), [201, 409, 409, 409])
        receipt = next(r.json()["hold_id"] for r in attempts if r.status_code == 201)
        results = await asyncio.gather(*(self.confirm(receipt) for _ in range(5)))
        self.assertEqual(
            sorted(r.status_code for r in results), [201, 409, 409, 409, 409]
        )
        bid = next(r.json()["id"] for r in results if r.status_code == 201)
        cancellations = await asyncio.gather(*(self.cancel(bid) for _ in range(5)))
        self.assertEqual(
            sorted(r.status_code for r in cancellations), [200, 409, 409, 409, 409]
        )
        async with AsyncSessionLocal() as db:
            rows = (
                await db.scalars(select(Booking).where(Booking.court_id == self.court))
            ).all()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].status, "CANCELLED")
            self.assertEqual(rows[0].refund_paise, 15002)

    async def test_redis_down_one_exclusive_hold(self):
        missing = os.environ["SLOTLOCK_TEST_DIR"] + "/missing.sock"
        async with Redis.from_url("unix://" + missing) as offline:
            with patch.object(app.state, "redis", offline):
                ready = await self.client.get("/readyz")
                self.assertEqual(ready.status_code, 200)
                self.assertEqual(ready.json()["redis"], "degraded")
                self.assertEqual(
                    (await self.client.post("/auth/refresh")).status_code, 503
                )
                attempts = await asyncio.gather(
                    *(
                        self.client.post("/holds", headers=auth(token), json=self.slot)
                        for token in [self.owner, self.customer] * 4
                    )
                )
                self.assertEqual(
                    sorted(r.status_code for r in attempts), [201] + [409] * 7
                )
                receipt = next(
                    r.json()["hold_id"] for r in attempts if r.status_code == 201
                )
                self.assertEqual((await self.grid())[1]["status"], "HELD")
                key = uuid4().hex
                async with AsyncSessionLocal() as db:
                    hold = await db.get(HoldReceipt, UUID(receipt))
                    args = (
                        {}
                        if hold.is_personal
                        else dict(
                            channel="walkin",
                            customer_name="Player",
                            customer_phone="9000000000",
                        )
                    )
                    token = self.customer if hold.is_personal else self.owner
                result = await self.confirm(receipt, token, key, **args)
                self.assertEqual(result.status_code, 201)
                self.assertEqual((await self.grid())[1]["status"], "BOOKED")
        self.assertEqual(
            (await self.confirm(receipt, token, key, **args)).json(), result.json()
        )
        async with AsyncSessionLocal() as db:
            self.assertEqual(
                await db.scalar(
                    select(func.count())
                    .select_from(Booking)
                    .where(Booking.court_id == self.court)
                ),
                1,
            )
            self.assertEqual(
                await db.scalar(
                    select(func.count())
                    .select_from(HoldReceipt)
                    .where(HoldReceipt.court_id == self.court)
                ),
                0,
            )

    async def test_in_flight_key_and_concurrent_retries(self):
        receipt = await self.hold()
        key = uuid4().hex
        async with AsyncSessionLocal() as db:
            await lock_key(db, self.user_id, key, "confirm", {})
            response = await self.confirm(receipt, key=key)
            self.assertEqual(response.status_code, 409)
            self.assertIn("in progress", response.json()["detail"])
        attempts = await asyncio.gather(
            *(self.confirm(receipt, key=key) for _ in range(5))
        )
        self.assertIn(201, [r.status_code for r in attempts])
        self.assertTrue(all(r.status_code in (201, 409) for r in attempts))
        replay = await self.confirm(receipt, key=key)
        self.assertTrue(
            all(r.json() == replay.json() for r in attempts if r.status_code == 201)
        )
        async with AsyncSessionLocal() as db:
            self.assertEqual(
                await db.scalar(
                    select(func.count())
                    .select_from(Booking)
                    .where(Booking.court_id == self.court)
                ),
                1,
            )

    async def test_replay_preserves_pre_upgrade_timestamp(self):
        receipt = await self.hold()
        key = uuid4().hex
        snapshot = (await self.confirm(receipt, key=key)).json()
        self.assertTrue(snapshot["created_at"].endswith("Z"))
        original_zone = datetime.fromisoformat(self.slot["start"]).tzinfo
        created = datetime.fromisoformat(snapshot["created_at"])
        snapshot["created_at"] = created.astimezone(original_zone).isoformat()
        bid = snapshot["id"]
        cancel_key = uuid4().hex
        cancelled = (await self.cancel(bid, key=cancel_key)).json()
        for body in (snapshot, cancelled):
            for field in ("start", "end"):
                self.assertTrue(body[field].endswith("+05:30"))
                body[field] = (
                    datetime.fromisoformat(body[field]).astimezone(UTC).isoformat()
                )
        async with AsyncSessionLocal.begin() as db:
            saved = await db.get(IdempotencyKey, (self.user_id, key))
            saved.response_body = snapshot
            saved = await db.get(IdempotencyKey, (self.user_id, cancel_key))
            saved.response_body = cancelled
        self.assertEqual((await self.confirm(receipt, key=key)).json(), snapshot)
        self.assertEqual((await self.cancel(bid, key=cancel_key)).json(), cancelled)
        self.assertEqual((await self.cancel(bid, key=key)).status_code, 422)
        fresh = await self.client.get(f"/bookings/{bid}", headers=auth(self.customer))
        self.assertEqual(fresh.json()["start"], self.slot["start"])

    async def test_failed_key_write_rolls_back_confirm_and_cancel(self):
        receipt = await self.hold()
        key = uuid4().hex
        save = booking.save_result

        async def fail(db, user_id, key, request_hash, code, body):
            await save(db, user_id, key, None, code, body)

        with patch.object(booking, "save_result", fail):
            self.assertEqual((await self.confirm(receipt, key=key)).status_code, 503)
        async with AsyncSessionLocal() as db:
            self.assertIsNone(await db.get(IdempotencyKey, (self.user_id, key)))
            self.assertIsNone(
                await db.scalar(select(Booking).where(Booking.court_id == self.court))
            )
            self.assertIsNotNone(await db.get(HoldReceipt, UUID(receipt)))
        self.assertEqual((await self.grid())[1]["status"], "HELD")
        success = await self.confirm(receipt, key=key)
        self.assertEqual(success.status_code, 201)
        bid = success.json()["id"]
        cancel_key = uuid4().hex
        with patch.object(booking, "save_result", fail):
            self.assertEqual((await self.cancel(bid, key=cancel_key)).status_code, 503)
        async with AsyncSessionLocal() as db:
            row = await db.get(Booking, bid)
            self.assertEqual(row.status, "CONFIRMED")
            self.assertIsNone(row.cancelled_at)
            self.assertIsNone(row.refund_paise)
            self.assertIsNone(await db.get(IdempotencyKey, (self.user_id, cancel_key)))
        self.assertEqual((await self.cancel(bid, key=cancel_key)).status_code, 200)

    async def test_timeout_skips_more_redis_work_and_releases_connection(self):
        async def timeout(*args, **kwargs):
            self.assertEqual(engine.pool.checkedout(), 0)
            raise RedisTimeout()

        with (
            patch.object(self.redis, "eval", side_effect=timeout) as bucket,
            patch.object(self.redis, "set") as set_key,
        ):
            receipt = await self.hold()
            bucket.assert_called_once()
            set_key.assert_not_called()
        self.assertEqual((await self.confirm(receipt)).status_code, 201)

    async def test_slow_redis_does_not_keep_read_connections(self):
        async def timeout(*args, **kwargs):
            self.assertEqual(engine.pool.checkedout(), 0)
            raise RedisTimeout()

        with (
            patch.object(self.redis, "ping", side_effect=timeout),
            patch.object(self.redis, "mget", side_effect=timeout),
            patch.object(self.redis, "set", side_effect=timeout),
        ):
            ready = await self.client.get("/readyz")
            self.assertEqual(ready.json()["redis"], "degraded")
            receipt = await self.hold()
            self.assertEqual((await self.grid())[1]["status"], "HELD")
        self.assertEqual((await self.confirm(receipt)).status_code, 201)

    async def test_expiry_during_flush_rolls_back_receipt(self):
        flush = AsyncSession.flush

        async def delayed(db, *args, **kwargs):
            await flush(db, *args, **kwargs)
            for row in db.identity_map.values():
                if isinstance(row, HoldReceipt):
                    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)

        with patch.object(AsyncSession, "flush", delayed):
            response = await self.client.post(
                "/holds", headers=auth(self.customer), json=self.slot
            )
        self.assertEqual(response.status_code, 410)
        self.assertEqual((await self.grid())[1]["status"], "FREE")
        async with AsyncSessionLocal() as db:
            self.assertIsNone(
                await db.scalar(
                    select(HoldReceipt).where(HoldReceipt.court_id == self.court)
                )
            )

    async def test_worker_skips_locked_receipts_and_preserves_live(self):
        expired = await self.hold()
        other = (await self.grid())[0]
        async with AsyncSessionLocal.begin() as db:
            await db.execute(
                update(HoldReceipt)
                .where(HoldReceipt.id == UUID(expired))
                .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )
        active = await self.hold(
            slot={"court_id": self.court, "start": other["start"], "end": other["end"]}
        )
        self.assertEqual((await self.confirm(expired)).status_code, 410)
        async with AsyncSessionLocal() as db:
            await db.get(HoldReceipt, UUID(expired), with_for_update=True)
            await purge_expired_holds()
        async with AsyncSessionLocal() as db:
            self.assertIsNotNone(await db.get(HoldReceipt, UUID(expired)))
        self.assertEqual(await purge_expired_holds(), 1)
        async with AsyncSessionLocal() as db:
            self.assertIsNone(await db.get(HoldReceipt, UUID(expired)))
        self.assertEqual((await self.confirm(active)).status_code, 201)

    async def test_token_bucket_and_explicit_retry_after(self):
        with patch.object(settings, "HOLD_BUCKET_CAPACITY", 1):
            await self.hold()
            response = await self.client.post(
                "/holds", headers=auth(self.customer), json=self.slot
            )
            self.assertEqual(response.status_code, 429)
            self.assertGreater(int(response.headers["Retry-After"]), 0)
