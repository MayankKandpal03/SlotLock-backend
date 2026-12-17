import unittest
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from httpx import ASGITransport, AsyncClient

from app.main import app

POLICY = """pricing:
  base_paise: 10001
  peak: {days: [mon, tue, wed, thu, fri, sat, sun], from: "18:00", to: "19:00", multiplier: 1.5}
cancellation:
  refund_tiers:
    - {hours_before: 24, refund_pct: 100}
    - {hours_before: 6, refund_pct: 50}
    - {hours_before: 0, refund_pct: 0}
"""


def signup(role="user"):
    name = uuid4().hex
    return {
        "username": name,
        "email": f"{name}@example.org",
        "password": uuid4().hex,
        "age": 23,
        "contact": "9000000000",
        "role": role,
    }


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def keyed(token, key=None):
    return {**auth(token), "Idempotency-Key": key or uuid4().hex}


class ApiCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.redis = app.state.redis
        self.client = await self.new_client()

    async def new_client(self):
        return await self.enterAsyncContext(
            AsyncClient(transport=ASGITransport(app=app), base_url="https://test.local")
        )

    async def register(self, role="user", path="/auth/register"):
        data = signup(role)
        result = await self.client.post(path, json=data)
        self.assertEqual(result.status_code, 201 if path == "/auth/register" else 202)
        return data

    async def login(self, data, client=None):
        response = await (client or self.client).post(
            "/auth/login", json={k: data[k] for k in ("email", "password")}
        )
        self.assertEqual(response.status_code, 200)
        return response.json()["access_token"], response.json()["user"]["id"]

    async def account(self, role="user"):
        return await self.login(await self.register(role))


class VenueCase(ApiCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.owner, self.owner_id = await self.account("owner")
        self.customer, self.user_id = await self.account()
        self.venue_data = {
            "name": uuid4().hex,
            "timezone": "Asia/Kolkata",
            "address": "Delhi",
        }
        self.venue_id = await self.create_venue(self.owner)
        self.venue = f"/venues/{self.venue_id}"
        self.court_data = {
            "name": "Court 1",
            "sport": "tennis",
            "slot_minutes": 60,
            "opens_at": "17:00",
            "closes_at": "20:00",
        }
        result = await self.client.post(
            self.venue + "/courts", headers=auth(self.owner), json=self.court_data
        )
        self.assertEqual(result.status_code, 201)
        self.court = result.json()["id"]
        self.date = (datetime.now(UTC).date() + timedelta(days=4)).isoformat()
        self.grid_path = f"/courts/{self.court}/availability?date={self.date}"
        self.slot = {
            "court_id": self.court,
            "start": f"{self.date}T18:00:00+05:30",
            "end": f"{self.date}T19:00:00+05:30",
        }

    async def create_venue(self, token):
        response = await self.client.post(
            "/venues", headers=auth(token), json=self.venue_data
        )
        self.assertEqual(response.status_code, 201)
        return response.json()["id"]

    async def publish(self, source=POLICY, token=None):
        return await self.client.post(
            self.venue + "/rules",
            headers={**auth(token or self.owner), "Content-Type": "application/yaml"},
            content=source,
        )

    async def grid(self):
        response = await self.client.get(self.grid_path, headers=auth(self.customer))
        self.assertEqual(response.status_code, 200)
        return response.json()["slots"]

    async def invite(self, venue=None):
        path = (venue or self.venue) + "/staff"
        invited = await self.client.post(
            path, json={"user_id": self.user_id}, headers=auth(self.owner)
        )
        self.assertEqual(invited.status_code, 201)
        accepted = await self.client.post(path + "/accept", headers=auth(self.customer))
        self.assertEqual(accepted.status_code, 200)


class BookingCase(VenueCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        policy = await self.publish()
        self.assertEqual(policy.status_code, 201)

    async def hold(self, token=None, slot=None):
        response = await self.client.post(
            "/holds", headers=auth(token or self.customer), json=slot or self.slot
        )
        self.assertEqual(response.status_code, 201)
        return response.json()["hold_id"]

    async def confirm(self, hold_id, token=None, key=None, **customer):
        return await self.client.post(
            "/confirm",
            headers=keyed(token or self.customer, key),
            json={"hold_id": hold_id, "channel": "app", **customer},
        )

    async def cancel(self, booking_id, token=None, key=None):
        return await self.client.post(
            f"/bookings/{booking_id}/cancel", headers=keyed(token or self.customer, key)
        )
