import asyncio
from datetime import timedelta

from sqlalchemy import func, text, update

from app.core import AsyncSessionLocal
from app.main import app
from app.model import Booking

from .support import BookingCase, auth


class Dashboard(BookingCase):
    async def test_new_venue_notifies_only_on_commit(self):
        queue = asyncio.Queue()
        listeners = app.state.changes.listeners
        listeners.add(queue)
        self.addCleanup(listeners.discard, queue)
        self.venue_data["name"] = "New " + self.venue_data["name"]
        venue_id = await self.create_venue(self.owner)
        async with asyncio.timeout(2):
            while await queue.get() != f"{venue_id},0":
                pass
        duplicate = await self.client.post(
            "/venues", headers=auth(self.owner), json=self.venue_data
        )
        self.assertEqual(duplicate.status_code, 409)
        self.venue_data["name"] = "Another " + self.venue_data["name"]
        next_id = await self.create_venue(self.owner)
        self.assertEqual(await asyncio.wait_for(queue.get(), 2), f"{next_id},0")

    async def test_closure_bounds_and_archived_target(self):
        path = self.venue + "/closures"
        headers = auth(self.owner)
        for end in (
            "9999-12-31T23:59:00Z",
            "2035-01-01T00:00",
            4102444800,
            "4102444800",
        ):
            with self.subTest(end=end):
                result = await self.client.post(
                    path, headers=headers, json=dict(self.slot, end=end)
                )
                self.assertEqual(result.status_code, 422)
        result = await self.client.post(
            path, headers=headers, json=dict(self.slot, start="0001-01-01T00:00:00Z")
        )
        self.assertEqual(result.status_code, 422)
        self.assertEqual((await self.client.get(path, headers=headers)).json(), [])
        self.assertEqual([s["status"] for s in await self.grid()], ["FREE"] * 3)
        await self.client.delete(f"{self.venue}/courts/{self.court}", headers=headers)
        result = await self.client.post(path, headers=headers, json=self.slot)
        self.assertEqual(result.status_code, 404)

    async def test_scheduled_closure_requires_an_explicit_target(self):
        path = self.venue + "/closures"
        headers = auth(self.owner)
        times = {"start": self.slot["start"], "end": self.slot["end"]}
        invalid = await self.client.post(path, headers=headers, json=times)
        self.assertEqual(invalid.status_code, 422)
        self.assertIn("court", invalid.json()["errors"][0]["message"])
        all_courts = await self.client.post(
            path, headers=headers, json=dict(times, court_id=None)
        )
        self.assertEqual(all_courts.status_code, 201)
        self.assertIsNone(all_courts.json()["court_id"])

    async def test_owner_can_resume_legacy_closure_by_id(self):
        async with AsyncSessionLocal.begin() as db:
            cid = await db.scalar(
                text(
                    """INSERT INTO closures (venue_id, start, "end")
                VALUES (:venue, now(), '9999-12-31T23:59:00Z') RETURNING id"""
                ),
                {"venue": self.venue_id},
            )
        path = f"{self.venue}/closures/{cid}"
        with self.subTest("list"):
            listing = await self.client.get(
                self.venue + "/closures", headers=auth(self.owner)
            )
            self.assertEqual(listing.status_code, 200)
            self.assertEqual(listing.json()[0]["id"], cid)
            self.assertEqual(listing.json()[0]["end"], "9999-12-31T23:59:00Z")
        with self.subTest("grid"):
            self.assertEqual([s["status"] for s in await self.grid()], ["CLOSED"] * 3)
        with self.subTest("hold"):
            blocked = await self.client.post(
                "/holds", headers=auth(self.customer), json=self.slot
            )
            self.assertEqual(blocked.status_code, 409)
        other, _ = await self.account("owner")
        self.assertEqual(
            (await self.client.delete(path, headers=auth(other))).status_code, 403
        )
        self.assertEqual(
            (await self.client.delete(path, headers=auth(self.owner))).status_code, 204
        )
        self.assertEqual(
            (await self.client.delete(path, headers=auth(self.owner))).status_code, 404
        )
        self.assertEqual([s["status"] for s in await self.grid()], ["FREE"] * 3)

    async def test_directory_and_archive_access(self):
        path = self.venue + "/staff"
        headers = auth(self.owner)
        self.assertEqual(
            (await self.client.get(path, headers=auth(self.customer))).status_code, 403
        )
        await self.client.post(path, headers=headers, json={"user_id": self.user_id})
        pending = await self.client.get(path, headers=headers)
        self.assertEqual(pending.status_code, 200)
        self.assertIsNone(pending.json()[0]["accepted_at"])
        self.assertTrue(pending.json()[0]["username"])
        await self.client.post(path + "/accept", headers=auth(self.customer))
        self.assertIsNotNone(
            (await self.client.get(path, headers=headers)).json()[0]["accepted_at"]
        )
        self.assertEqual(
            (
                await self.client.delete(self.venue, headers=auth(self.customer))
            ).status_code,
            403,
        )
        self.assertEqual(
            (await self.client.delete(self.venue, headers=headers)).status_code, 204
        )
        self.assertEqual(
            (await self.client.get("/me", headers=auth(self.customer))).json()["role"],
            "user",
        )
        self.assertEqual(
            (await self.client.get(self.venue, headers=headers)).status_code, 404
        )
        self.assertEqual(
            (
                await self.client.post(
                    self.venue + "/courts", headers=headers, json=self.court_data
                )
            ).status_code,
            404,
        )

    async def test_pause_and_range(self):
        path = self.venue + "/closures"
        headers = auth(self.owner)
        receipt = await self.hold()
        self.assertEqual(
            (
                await self.client.post(path, headers=auth(self.customer), json={})
            ).status_code,
            403,
        )
        pause = await self.client.post(path, headers=headers, json={})
        self.assertEqual(pause.status_code, 201)
        self.assertEqual(
            [s["status"] for s in await self.grid()], ["CLOSED", "HELD", "CLOSED"]
        )
        self.assertEqual((await self.confirm(receipt)).status_code, 201)
        self.assertEqual(
            (
                await self.client.delete(
                    f"{path}/{pause.json()['id']}", headers=headers
                )
            ).status_code,
            204,
        )
        closure = dict(self.slot, start=self.slot["start"].replace("18:00", "17:30"))
        self.assertEqual(
            (await self.client.post(path, headers=headers, json=closure)).status_code,
            201,
        )
        self.assertEqual(
            [s["status"] for s in await self.grid()], ["CLOSED", "BOOKED", "FREE"]
        )
        first = (await self.grid())[0]
        for token in (self.customer, self.owner):
            blocked = await self.client.post(
                "/holds",
                headers=auth(token),
                json=dict(court_id=self.court, start=first["start"], end=first["end"]),
            )
            self.assertEqual(blocked.status_code, 409)
        self.assertEqual(
            (
                await self.client.post(
                    path, headers=headers, json={"start": self.slot["start"]}
                )
            ).status_code,
            422,
        )
        self.assertEqual(len((await self.client.get(path, headers=headers)).json()), 1)

    async def test_ongoing_booking_blocks_archive_until_end(self):
        booking = (await self.confirm(await self.hold())).json()

        async def move(end):
            now = func.statement_timestamp()
            async with AsyncSessionLocal.begin() as db:
                await db.execute(
                    update(Booking)
                    .where(Booking.id == booking["id"])
                    .values(during=func.tstzrange(now - timedelta(hours=1), now + end))
                )

        await move(timedelta(minutes=15))
        for path in (self.venue, f"{self.venue}/courts/{self.court}"):
            response = await self.client.delete(path, headers=auth(self.owner))
            self.assertEqual(response.status_code, 409)
        await move(timedelta(seconds=-1))
        response = await self.client.delete(self.venue, headers=auth(self.owner))
        self.assertEqual(response.status_code, 204)

    async def test_archive_guards_history_and_race(self):
        path = f"{self.venue}/courts/{self.court}"
        headers = auth(self.owner)
        receipt = await self.hold()
        self.assertEqual(
            (await self.client.delete(path, headers=headers)).status_code, 409
        )
        booking = (await self.confirm(receipt)).json()
        self.assertEqual(
            (await self.client.delete(self.venue, headers=headers)).status_code, 409
        )
        self.assertEqual(
            (await self.client.delete(path, headers=headers)).status_code, 409
        )
        await self.cancel(booking["id"])
        attempt, archive = await asyncio.gather(
            self.client.post("/holds", headers=auth(self.customer), json=self.slot),
            self.client.delete(path, headers=headers),
        )
        self.assertIn(
            (attempt.status_code, archive.status_code), [(201, 409), (404, 204)]
        )
        if attempt.status_code == 201:
            await self.client.delete(
                "/holds/" + attempt.json()["hold_id"], headers=auth(self.customer)
            )
            self.assertEqual(
                (await self.client.delete(path, headers=headers)).status_code, 204
            )
        self.assertEqual(
            (await self.client.get(self.venue, headers=headers)).json()["courts"], []
        )
        self.assertEqual(
            (await self.client.get(self.grid_path, headers=headers)).status_code, 404
        )
        self.assertEqual(
            (await self.client.delete(self.venue, headers=headers)).status_code, 204
        )
        self.assertEqual(
            (
                await self.client.get(
                    f"/bookings/{booking['id']}", headers=auth(self.customer)
                )
            ).status_code,
            200,
        )
        self.assertEqual(
            (
                await self.client.get(
                    self.venue + "?history=true", headers=auth(self.customer)
                )
            ).json()["courts"][0]["id"],
            self.court,
        )


class Pricing(BookingCase):
    async def test_weekday_window_and_court_quote(self):
        from datetime import date

        day = date.fromisoformat(self.date).strftime("%a").lower()
        source = f"""pricing:
  base_paise: 1000
  weekday_paise: {{{day}: 1250}}
  windows:
    - {{days: [{day}], from: "17:00", to: "18:00", multiplier: 1.25}}
    - {{days: [{day}], from: "18:00", to: "19:00", multiplier: 1.5}}
cancellation:
  refund_tiers: [{{hours_before: 0, refund_pct: 0}}]
"""
        self.assertEqual((await self.publish(source)).status_code, 201)
        self.assertEqual(
            [s["price_paise"] for s in await self.grid()], [1563, 1875, 1250]
        )
        self.assertEqual(
            (
                await self.publish(source.replace('to: "18:00"', 'to: "18:01"'))
            ).status_code,
            422,
        )
        court = source.replace(
            "  base_paise: 1000",
            f"""  base_paise: 1000
  courts:
    - court_id: {self.court}
      base_paise: 750
      weekday_paise: {{{day}: 1501}}
      windows:
        - {{days: [{day}], from: "18:00", to: "24:00", multiplier: 2.5}}""",
        )
        self.assertEqual(
            (
                await self.publish(
                    court.replace(f"court_id: {self.court}", "court_id: 2147483647")
                )
            ).status_code,
            422,
        )
        self.assertEqual((await self.publish(court)).status_code, 201)
        self.assertEqual(
            [s["price_paise"] for s in await self.grid()], [1501, 3753, 3753]
        )
        held = await self.hold()
        await self.publish(source)
        self.assertEqual((await self.confirm(held)).json()["price_paise"], 3753)
