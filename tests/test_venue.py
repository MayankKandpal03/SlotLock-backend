import asyncio
from datetime import UTC, date, datetime, time, timedelta
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.core import settings
from app.domain.rules import Facts, decide
from app.domain.slots import day_slots
from app.service.rules import parse_rules

from .support import POLICY, ApiCase, VenueCase, auth, keyed


class Venues(VenueCase):
    async def test_pending_invitations_are_private_and_rejectable(self):
        inbox = "/venues/staff/invitations"
        customer, owner = auth(self.customer), auth(self.owner)
        other, _ = await self.account()
        path = self.venue + "/staff"
        data = {"user_id": self.user_id}
        first = {"venue_id": self.venue_id, **self.venue_data}
        self.venue_data["name"] = "West court"
        second_id = await self.create_venue(self.owner)
        second = f"/venues/{second_id}/staff"
        self.assertEqual((await self.client.get(inbox, headers=customer)).json(), [])
        for url in [path, second]:
            self.assertEqual(
                (await self.client.post(url, json=data, headers=owner)).status_code, 201
            )
        pending = (await self.client.get(inbox, headers=customer)).json()
        self.assertCountEqual(
            pending, [first, {"venue_id": second_id, **self.venue_data}]
        )
        self.assertEqual((await self.client.get(inbox, headers=auth(other))).json(), [])
        reject = path + "/reject"
        self.assertEqual((await self.client.get(inbox, headers=owner)).status_code, 403)
        self.assertEqual(
            (await self.client.post(reject, headers=owner)).status_code, 403
        )
        self.assertEqual(
            (await self.client.post(reject, headers=auth(other))).status_code, 404
        )
        self.assertEqual(
            (await self.client.post(reject, headers=customer)).status_code, 204
        )
        self.assertEqual(
            (await self.client.post(reject, headers=customer)).status_code, 404
        )
        self.assertEqual((await self.client.get(path, headers=owner)).json(), [])
        self.assertEqual(
            (await self.client.get(inbox, headers=customer)).json(),
            [{"venue_id": second_id, **self.venue_data}],
        )
        self.assertEqual(
            (await self.client.get("/me", headers=customer)).json()["role"], "user"
        )
        self.assertEqual(
            (await self.client.post(path, json=data, headers=owner)).status_code, 201
        )
        removed = await self.client.delete(f"{second}/{self.user_id}", headers=owner)
        self.assertEqual(removed.status_code, 204)
        self.assertEqual(
            (await self.client.get(inbox, headers=customer)).json(), [first]
        )
        await self.client.delete(self.venue, headers=owner)
        self.assertEqual((await self.client.get(inbox, headers=customer)).json(), [])
        self.assertEqual(
            (await self.client.post(reject, headers=customer)).status_code, 404
        )

    async def test_one_invitation_has_only_one_outcome(self):
        staff = self.venue + "/staff"
        customer = auth(self.customer)
        await self.client.post(
            staff, json={"user_id": self.user_id}, headers=auth(self.owner)
        )
        accepted, rejected = await asyncio.gather(
            self.client.post(staff + "/accept", headers=customer),
            self.client.post(staff + "/reject", headers=customer),
        )
        self.assertIn(
            (accepted.status_code, rejected.status_code), [(200, 403), (404, 204)]
        )
        roster = (await self.client.get(staff, headers=auth(self.owner))).json()
        role = (await self.client.get("/me", headers=customer)).json()["role"]
        if accepted.status_code == 200:
            self.assertEqual(role, "staff")
            self.assertIsNotNone(roster[0]["accepted_at"])
        else:
            self.assertEqual(role, "user")
            self.assertEqual(roster, [])
            await self.invite()
        self.assertEqual(
            (
                await self.client.get("/venues/staff/invitations", headers=customer)
            ).status_code,
            403,
        )
        self.assertEqual(
            (await self.client.post(staff + "/reject", headers=customer)).status_code,
            403,
        )

    async def test_catalog_scope_and_pagination(self):
        headers = auth(self.customer)
        result = await self.client.get(self.venue, headers=headers)
        self.assertEqual(result.json()["courts"][0]["id"], self.court)
        self.assertEqual(
            (
                await self.client.post("/venues", headers=headers, json=self.venue_data)
            ).status_code,
            403,
        )
        self.assertEqual(
            (
                await self.client.post(
                    "/venues", headers=auth(self.owner), json=self.venue_data
                )
            ).status_code,
            409,
        )
        self.venue_data["name"] = uuid4().hex
        new_id = await self.create_venue(self.owner)
        first = (await self.client.get("/venues?limit=1", headers=headers)).json()
        self.assertEqual(first["items"][0]["id"], new_id)
        second = await self.client.get(
            "/venues",
            params={"limit": 1, "cursor": first["next_cursor"]},
            headers=headers,
        )
        self.assertEqual(second.json()["items"][0]["id"], self.venue_id)
        for suffix in ("?limit=101", "?limit=0", "?cursor=!!", "/0", "/2147483648"):
            self.assertEqual(
                (
                    await self.client.get("/venues" + suffix, headers=headers)
                ).status_code,
                422,
            )
        self.assertEqual(
            (await self.client.get("/venues/2147483647", headers=headers)).status_code,
            404,
        )

    async def test_ownership_invitations_and_concurrent_acceptance(self):
        other_owner, _ = await self.account("owner")
        foreign = auth(other_owner)
        staff = self.venue + "/staff"
        data = {"user_id": self.user_id}
        self.assertEqual(
            (await self.client.post(staff, json=data, headers=foreign)).status_code, 403
        )
        self.assertEqual(
            (
                await self.client.post(
                    self.venue + "/courts", json=self.court_data, headers=foreign
                )
            ).status_code,
            403,
        )
        self.assertEqual((await self.publish(token=other_owner)).status_code, 403)
        self.assertEqual((await self.publish()).status_code, 201)
        self.assertEqual(
            (await self.client.get(self.venue + "/rules", headers=foreign)).status_code,
            403,
        )
        self.assertEqual(
            (
                await self.client.post(staff, headers=auth(self.owner), json=data)
            ).status_code,
            201,
        )
        self.assertEqual(
            (
                await self.client.get(
                    self.venue + "/rules", headers=auth(self.customer)
                )
            ).status_code,
            403,
        )
        other_id = await self.create_venue(other_owner)
        alternate = f"/venues/{other_id}/staff"
        self.assertEqual(
            (await self.client.post(alternate, json=data, headers=foreign)).status_code,
            201,
        )
        paths = [staff, alternate]
        results = await asyncio.gather(
            *(
                self.client.post(path + "/accept", headers=auth(self.customer))
                for path in paths
            )
        )
        self.assertEqual(sorted(r.status_code for r in results), [200, 403])
        winner = next(i for i, r in enumerate(results) if r.status_code == 200)
        headers = [auth(self.owner), foreign]
        for index in (1 - winner, winner):
            deleted = await self.client.delete(
                paths[index] + f"/{self.user_id}", headers=headers[index]
            )
            self.assertEqual(deleted.status_code, 204)
            me = await self.client.get("/me", headers=auth(self.customer))
            self.assertEqual(me.json()["role"], "user" if index == winner else "staff")

    async def test_rules_validation_history_and_serialization(self):
        result = await self.client.get(self.grid_path, headers=auth(self.customer))
        self.assertEqual(result.status_code, 409)
        for amount in (
            "01000",
            "0xFF",
            "1:30",
            "-1",
            "2147483648",
            "!!int ''",
            "&a 10",
            "1.2",
        ):
            with self.subTest(amount=amount):
                response = await self.publish(POLICY.replace("10001", amount))
                self.assertEqual(response.status_code, 422)
        for source in (
            "!!map [x]",
            "[",
            "*missing",
            POLICY + "pricing: {}\n",
            POLICY.replace("hours_before: 0", "hours_before: 1"),
            POLICY.replace("refund_pct: 50", "refund_pct: 101"),
            POLICY.replace("1.5", "0"),
        ):
            self.assertEqual((await self.publish(source)).status_code, 422)
        await self.invite()
        self.assertEqual((await self.publish(token=self.customer)).status_code, 403)
        results = await asyncio.gather(
            *(self.publish("version: 1\n" + POLICY) for _ in range(2))
        )
        self.assertEqual(sorted(r.status_code for r in results), [201, 409])
        results = await asyncio.gather(*(self.publish() for _ in range(3)))
        self.assertEqual(sorted(r.json()["version"] for r in results), [2, 3, 4])
        for suffix, version in (("", 4), ("?version=1", 1)):
            read = await self.client.get(
                self.venue + "/rules" + suffix, headers=auth(self.customer)
            )
            self.assertEqual(read.json()["version"], version)
        self.assertEqual(
            (
                await self.client.get(
                    self.venue + "/rules?version=99", headers=auth(self.owner)
                )
            ).status_code,
            404,
        )

    async def test_safe_validation_errors_and_slot_alignment(self):
        invalid = await self.client.post(
            "/confirm",
            json={"hold_id": uuid4().hex, "channel": "walkin"},
            headers=keyed(self.owner),
        )
        self.assertEqual(invalid.status_code, 422)
        self.assertIn("name and phone", invalid.json()["errors"][0]["message"])
        invalid = await self.client.post(
            self.venue + "/courts",
            headers=auth(self.owner),
            json={**self.court_data, "slot_minutes": 181},
        )
        self.assertIn("at least one slot", invalid.json()["errors"][0]["message"])
        invalid = await self.client.post(
            "/venues",
            headers=auth(self.owner),
            json={**self.venue_data, "timezone": "localtime"},
        )
        self.assertEqual(invalid.status_code, 422)
        invalid = await self.client.post(
            "/auth/login",
            json={"password": "PRIVATE", "email": "PRIVATE", "PRIVATE": "secret"},
        )
        self.assertNotIn("PRIVATE", invalid.text)
        await self.publish()
        for overrides in (
            {"start": self.slot["end"]},
            {"start": self.slot["start"][:-6]},
            {"start": self.slot["start"].replace("18:00", "18:01")},
            {"end": self.slot["end"].replace("19:00", "19:01")},
        ):
            response = await self.client.post(
                "/holds", json={**self.slot, **overrides}, headers=auth(self.customer)
            )
            self.assertEqual(response.status_code, 422)


class Operations(ApiCase):
    async def test_all_bearer_routes_reject_missing_credentials(self):
        schema = (await self.client.get("/openapi.json")).json()
        protected = 0
        for path, operations in schema["paths"].items():
            for method, operation in operations.items():
                if {"HTTPBearer": []} not in operation.get("security", []):
                    continue
                protected += 1
                with self.subTest(method=method, path=path):
                    url = path.format(
                        court_id=1,
                        closure_id=1,
                        venue_id=1,
                        booking_id=1,
                        user_id=1,
                        session_id="example",
                        hold_id=uuid4(),
                    )
                    denied = await self.client.request(method, url)
                    self.assertEqual(denied.status_code, 401)
                    self.assertEqual(denied.headers["www-authenticate"], "Bearer")
        self.assertEqual(protected, 32)

    async def test_docs_routes_health_and_metrics(self):
        self.assertEqual((await self.client.get("/docs")).status_code, 200)
        schema = (await self.client.get("/openapi.json")).json()
        self.assertEqual(sum(len(ops) for ops in schema["paths"].values()), 43)
        self.assertIn(
            "Idempotency-Key",
            [p["name"] for p in schema["paths"]["/confirm"]["post"]["parameters"]],
        )
        self.assertIn(
            "application/yaml",
            schema["paths"]["/venues/{venue_id}/rules"]["post"]["requestBody"][
                "content"
            ],
        )
        health = await self.client.get(
            "/healthz", headers={"X-Request-ID": "reference-42"}
        )
        self.assertEqual(health.headers["X-Request-ID"], "reference-42")
        self.assertEqual(health.json()["status"], "ok")
        self.assertEqual(
            (await self.client.get("/readyz")).json(), {"postgres": "ok", "redis": "ok"}
        )
        self.assertEqual((await self.client.get("/metrics")).status_code, 403)
        metrics = await self.client.get(
            "/metrics",
            headers={"X-Metrics-Token": settings.METRICS_TOKEN.get_secret_value()},
        )
        self.assertEqual(metrics.status_code, 200)
        for series in (
            "slotlock_requests_total",
            "slotlock_request_seconds",
            "slotlock_holds_total",
            "slotlock_confirms_total",
        ):
            self.assertIn(series, metrics.text)
        missing = await self.client.get("/me")
        self.assertEqual(missing.headers["content-type"], "application/problem+json")
        self.assertEqual(missing.json()["request_id"], missing.headers["X-Request-ID"])
        self.assertEqual(missing.headers["www-authenticate"], "Bearer")

    async def test_unavailable_db_and_auth_throttle(self):
        from sqlalchemy.exc import OperationalError

        with patch(
            "sqlalchemy.ext.asyncio.AsyncSession.execute",
            side_effect=OperationalError("hidden", {}, Exception("hidden")),
        ):
            response = await self.client.get("/readyz")
            self.assertEqual(response.status_code, 503)
            self.assertNotIn("hidden", response.text)
        with patch.object(settings, "AUTH_REQUESTS_PER_MINUTE", 0):
            response = await self.client.post("/auth/login", json={})
            self.assertEqual(response.status_code, 429)
            self.assertGreater(int(response.headers["Retry-After"]), 0)

    async def test_real_elapsed_time_and_price_boundaries(self):
        zone = ZoneInfo("America/New_York")
        for day, size in ((date(2026, 3, 8), 3), (date(2026, 11, 1), 5)):
            grid = day_slots(day, zone, time(0), time(4), 60)
            self.assertEqual(len(grid), size)
            self.assertTrue(
                all(end - start == timedelta(hours=1) for start, end in grid)
            )
            self.assertTrue(all(a[1] == b[0] for a, b in zip(grid, grid[1:])))
        policy = parse_rules(POLICY)
        start = datetime(2027, 3, 10, 18, tzinfo=UTC)
        for minutes, amount in ((-1, 10001), (0, 15002), (59, 15002), (60, 10001)):
            self.assertEqual(
                decide(Facts(start + timedelta(minutes=minutes)), policy, 1).outcome,
                amount,
            )
        for seconds, amount in (
            (86401, 10001),
            (86400, 10001),
            (86399, 5001),
            (21600, 5001),
            (21599, 0),
        ):
            self.assertEqual(
                decide(
                    Facts(start, start - timedelta(seconds=seconds), 10001), policy, 1
                ).outcome,
                amount,
            )
