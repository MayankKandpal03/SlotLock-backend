import asyncio
import threading
from datetime import UTC, datetime, timedelta
from email import policy
from email.parser import BytesParser
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import update

from app.core import AsyncSessionLocal, engine, security, settings
from app.core.errors import UnavailableError
from app.model import RefreshSession, User

from .support import ApiCase, auth, signup


class Authentication(ApiCase):
    async def test_password_work_returns_the_read_connection(self):
        account = await self.register()
        checked_out = []
        call = security._call_hasher

        def observe(*args):
            checked_out.append(engine.pool.checkedout())
            return call(*args)

        with patch.object(security, "_call_hasher", observe):
            token, _ = await self.login(account)
            changed = await self.client.post(
                "/auth/change_password",
                headers=auth(token),
                json={
                    "current_password": account["password"],
                    "new_password": uuid4().hex,
                },
            )
            self.assertEqual(changed.status_code, 204)
            with patch("app.service.password.send_reset_email") as mail:
                await self.client.post(
                    "/auth/forgot_password", json={"email": account["email"]}
                )
            reset = await self.client.post(
                "/auth/reset_password",
                json={"token": mail.await_args.args[1], "new_password": uuid4().hex},
            )
            self.assertEqual(reset.status_code, 204)
        self.assertEqual(checked_out, [0, 0, 0, 0])

    async def test_duplicate_signup_single_device_and_origins(self):
        data = signup()
        attempts = await asyncio.gather(
            *(self.client.post("/auth/register", json=data) for _ in range(3))
        )
        self.assertEqual(sorted(r.status_code for r in attempts), [201, 409, 409])
        credentials = {k: data[k] for k in ("email", "password")}
        untrusted = {"Origin": "https://other.invalid"}
        denied = await self.client.post(
            "/auth/login", headers=untrusted, json=credentials
        )
        self.assertEqual(denied.status_code, 403)
        for invalid in ({"email": signup()["email"]}, {"password": uuid4().hex}):
            response = await self.client.post("/auth/login", json=credentials | invalid)
            self.assertEqual(response.status_code, 401)
        old, _ = await self.login(data)
        with patch.object(settings, "SINGLE_DEVICE_LOGIN", True):
            current, _ = await self.login(data)
        self.assertEqual(
            (await self.client.get("/me", headers=auth(old))).status_code, 401
        )
        denied = await self.client.post("/auth/logout", headers=untrusted)
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(
            (await self.client.get("/me", headers=auth(current))).status_code, 200
        )

    async def test_inactive_account_and_expired_session(self):
        data = await self.register()
        token, user_id = await self.login(data)
        async with AsyncSessionLocal.begin() as db:
            await db.execute(
                update(RefreshSession)
                .where(RefreshSession.user_id == user_id)
                .values(sliding_expiry=datetime.now(UTC) - timedelta(seconds=1))
            )
        self.assertEqual(
            (await self.client.get("/me", headers=auth(token))).status_code, 401
        )
        self.assertEqual((await self.client.post("/auth/refresh")).status_code, 401)
        token, _ = await self.login(data)
        async with AsyncSessionLocal.begin() as db:
            await db.execute(
                update(User).where(User.id == user_id).values(is_active=False)
            )
        self.assertEqual(
            (await self.client.get("/me", headers=auth(token))).status_code, 401
        )
        self.assertEqual((await self.client.post("/auth/refresh")).status_code, 401)
        denied = await self.client.post(
            "/auth/login", json={k: data[k] for k in ("email", "password")}
        )
        self.assertEqual(denied.status_code, 401)

    async def test_revocation_clears_only_matching_cookie(self):
        data = await self.register()
        first, _ = await self.login(data)
        sessions = await self.client.get("/auth/sessions", headers=auth(first))
        first_path = "/auth/sessions/" + sessions.json()[0]["id"]
        current, _ = await self.login(data)
        cookie = self.client.cookies["refresh_token"]
        removed = await self.client.delete(first_path, headers=auth(current))
        self.assertEqual(removed.status_code, 204)
        self.assertEqual(self.client.cookies["refresh_token"], cookie)
        sessions = await self.client.get("/auth/sessions", headers=auth(current))
        path = "/auth/sessions/" + sessions.json()[0]["id"]
        removed = await self.client.delete(path, headers=auth(current))
        self.assertEqual(removed.status_code, 204)
        self.assertNotIn("refresh_token", self.client.cookies)
        new, _ = await self.login(data)
        removed = await self.client.post("/auth/logout_all", headers=auth(new))
        self.assertEqual(removed.status_code, 204)
        self.assertNotIn("refresh_token", self.client.cookies)

    async def test_registration_roles_duplicates_and_identity(self):
        for role in ("owner", "user"):
            path = f"/auth/register_{role}"
            data = await self.register(role, path)
            duplicate = await self.client.post(path, json=data)
            self.assertEqual(duplicate.status_code, 409)
            self.assertEqual(
                (await self.client.post(path, json=signup("staff"))).status_code, 422
            )
            other = "user" if role == "owner" else "owner"
            self.assertEqual(
                (await self.client.post(path, json=signup(other))).status_code, 422
            )
            token, user_id = await self.login(data)
            me = await self.client.get("/me", headers=auth(token))
            self.assertEqual(
                me.json(),
                {k: data[k] for k in ("email", "username", "role")} | {"id": user_id},
            )
            self.assertEqual(me.headers["cache-control"], "no-store")
        self.assertEqual((await self.client.get("/me")).status_code, 401)
        self.assertEqual(
            (await self.client.get("/me", headers=auth("invalid"))).status_code, 401
        )

    async def test_protected_routes_require_a_bearer_access_token(self):
        token, _ = await self.account()
        refresh = self.client.cookies["refresh_token"]
        for path in ("/me", "/auth/sessions"):
            for value in ("Bearer", f"Basic {token}", f"Bearer {refresh}"):
                response = await self.client.get(path, headers={"Authorization": value})
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers["www-authenticate"], "Bearer")

            response = await self.client.get(path, headers=auth(token))
            self.assertEqual(response.status_code, 200)

    async def test_rotation_absolute_expiry_and_replay(self):
        data = await self.register()
        token, user_id = await self.login(data)
        old = self.client.cookies["refresh_token"]
        async with AsyncSessionLocal.begin() as db:
            expiry = datetime.now(UTC) + timedelta(days=1)
            await db.execute(
                update(RefreshSession)
                .where(RefreshSession.user_id == user_id)
                .values(expires_at=expiry, sliding_expiry=expiry)
            )
        denied = await self.client.post(
            "/auth/refresh", headers={"Origin": "https://other.invalid"}
        )
        self.assertEqual(denied.status_code, 403)
        result = await self.client.post(
            "/auth/refresh", headers={"Origin": "https://test.local"}
        )
        self.assertEqual(result.status_code, 200)
        self.assertIn("GMT", result.headers["set-cookie"])
        self.assertNotEqual(old, self.client.cookies["refresh_token"])
        replay = await self.client.post(
            "/auth/refresh", headers={"Cookie": f"refresh_token={old}"}
        )
        self.assertEqual(replay.status_code, 401)
        self.assertEqual(
            (await self.client.get("/me", headers=auth(token))).status_code, 401
        )
        self.assertEqual((await self.client.post("/auth/refresh")).status_code, 401)

    async def test_parallel_refresh_invalidates_family(self):
        await self.account()
        cookie = {"Cookie": "refresh_token=" + self.client.cookies["refresh_token"]}
        results = await asyncio.gather(
            *(self.client.post("/auth/refresh", headers=cookie) for _ in range(2))
        )
        self.assertEqual(sorted(r.status_code for r in results), [200, 401])
        token = next(r.json()["access_token"] for r in results if r.status_code == 200)
        self.assertEqual(
            (await self.client.get("/me", headers=auth(token))).status_code, 401
        )

    async def test_session_isolation_and_cookie_ownership(self):
        a = await self.register()
        token, _ = await self.login(a)
        sessions = await self.client.get("/auth/sessions", headers=auth(token))
        session = sessions.json()[0]
        self.assertTrue(session["current"])
        other, _ = await self.account()
        cookie = self.client.cookies["refresh_token"]
        path = "/auth/sessions/" + session["id"]
        self.assertEqual(
            (await self.client.delete(path, headers=auth(other))).status_code, 404
        )
        self.assertEqual(
            (await self.client.delete(path, headers=auth(token))).status_code, 204
        )
        self.assertEqual(self.client.cookies["refresh_token"], cookie)
        self.assertEqual((await self.client.post("/auth/refresh")).status_code, 200)
        another = await self.new_client()
        second, _ = await self.login(a, another)
        self.assertEqual(
            (
                await self.client.post("/auth/logout_all", headers=auth(second))
            ).status_code,
            204,
        )
        self.assertEqual((await self.client.post("/auth/refresh")).status_code, 200)
        self.assertEqual((await another.post("/auth/refresh")).status_code, 401)
        self.assertEqual((await self.client.post("/auth/logout")).status_code, 204)
        self.assertNotIn("refresh_token", self.client.cookies)
        self.assertEqual((await self.client.post("/auth/logout")).status_code, 204)

    async def test_password_change_and_logout_others(self):
        data = await self.register()
        old, _ = await self.login(data)
        active, _ = await self.login(data)
        self.assertEqual(
            (
                await self.client.post("/auth/logout_others", headers=auth(active))
            ).status_code,
            204,
        )
        self.assertEqual(
            (await self.client.get("/me", headers=auth(old))).status_code, 401
        )
        other = await self.new_client()
        await self.login(data, other)
        change = {"current_password": data["password"], "new_password": uuid4().hex}
        endpoint = "/auth/change_password"
        bad = await self.client.post(
            endpoint,
            json={**change, "current_password": "incorrect"},
            headers=auth(active),
        )
        self.assertEqual(bad.status_code, 401)
        self.assertEqual(
            (
                await self.client.post(endpoint, json=change, headers=auth(active))
            ).status_code,
            204,
        )
        self.assertEqual((await other.post("/auth/refresh")).status_code, 401)
        self.assertEqual((await self.client.post("/auth/refresh")).status_code, 200)
        await self.login({**data, "password": change["new_password"]})

    async def test_login_limit_and_account_invalidation(self):
        data = await self.register()
        with patch.object(settings, "MAX_SESSIONS", 2):
            first, _ = await self.login(data)
            results = await asyncio.gather(
                *(
                    self.login(data, client)
                    for client in [await self.new_client() for _ in range(3)]
                )
            )
            self.assertEqual(
                (await self.client.get("/me", headers=auth(first))).status_code, 401
            )
            responses = [
                await self.client.get("/auth/sessions", headers=auth(token))
                for token, _ in results
            ]
            self.assertEqual(sorted(r.status_code for r in responses), [200, 200, 401])
            self.assertTrue(
                all(len(r.json()) == 2 for r in responses if r.status_code == 200)
            )

    async def test_password_reset_mail_and_single_use(self):
        account = await self.register()
        old, _ = await self.login(account)
        other, _ = await self.account()
        cookie = self.client.cookies["refresh_token"]
        mailbox = asyncio.Queue()

        async def smtp(reader, writer):
            try:
                writer.write(b"220 local SMTP\r\n")
                while line := await reader.readline():
                    command = line.split()[0].upper()
                    if command == b"DATA":
                        writer.write(b"354 send mail\r\n")
                        await writer.drain()
                        message = await reader.readuntil(b"\r\n.\r\n")
                        await mailbox.put(
                            BytesParser(policy=policy.default).parsebytes(message)
                        )
                    elif command == b"QUIT":
                        writer.write(b"221 bye\r\n")
                        break
                    writer.write(b"250 OK\r\n")
                    await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        async with await asyncio.start_server(smtp, "127.0.0.1", 0) as server:
            with patch.object(
                settings, "SMTP_PORT", server.sockets[0].getsockname()[1]
            ):
                response = await self.client.post(
                    "/auth/forgot_password", json={"email": account["email"]}
                )
                self.assertEqual(response.status_code, 202)
                unknown = await self.client.post(
                    "/auth/forgot_password", json={"email": signup()["email"]}
                )
                self.assertEqual(unknown.json(), response.json())
                message = await asyncio.wait_for(mailbox.get(), 3)
                self.assertTrue(mailbox.empty())
        self.assertEqual(message["To"], account["email"])
        url = next(
            line
            for line in message.get_content().splitlines()
            if line.startswith(f"{settings.APP_URL}reset-password?")
        )
        token = parse_qs(urlparse(url).query)["token"][0]
        reset = {"token": token, "new_password": uuid4().hex}
        results = await asyncio.gather(
            *(self.client.post("/auth/reset_password", json=reset) for _ in range(2))
        )
        self.assertEqual(sorted(r.status_code for r in results), [204, 400])
        self.assertEqual(self.client.cookies["refresh_token"], cookie)
        self.assertEqual(
            (await self.client.get("/me", headers=auth(old))).status_code, 401
        )
        self.assertEqual(
            (await self.client.get("/me", headers=auth(other))).status_code, 200
        )
        await self.login({**account, "password": reset["new_password"]})

    async def test_signing_settings(self):
        for invalid in (
            {"ACCESS_TOKEN_SECRET": "x" * 31},
            {"REFRESH_TOKEN_SECRET": " " * 33},
            {"ALGORITHM": "none"},
            {"ALGORITHM": "HS512"},
            {"ACCESS_TOKEN_SECRET": settings.REFRESH_TOKEN_SECRET},
        ):
            with self.assertRaises(ValidationError):
                type(settings)(_env_file=None, **(settings.model_dump() | invalid))
        type(settings)(_env_file=None, ACCESS_TOKEN_SECRET="x" * 32)

    async def test_hash_cancellation_holds_slot_until_thread_exits(self):
        started = threading.Event()
        release = threading.Event()

        def slow_hash(_):
            started.set()
            release.wait(timeout=3)
            return "done"

        with patch.object(security.password_hasher, "hash", side_effect=slow_hash):
            task = asyncio.create_task(security.hash_password("temporary"))
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                self.assertTrue(security._password_slots.acquire(blocking=False))
                try:
                    self.assertFalse(security._password_slots.acquire(blocking=False))
                finally:
                    security._password_slots.release()
            finally:
                release.set()
        with patch.object(security._password_slots, "acquire", return_value=False):
            with self.assertRaises(UnavailableError):
                await security.hash_password("temporary")
