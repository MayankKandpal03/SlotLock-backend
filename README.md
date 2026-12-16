# SlotLock backend

The FastAPI app uses Python 3.13+, uv, PostgreSQL and Redis. Run commands from
`Backend/`. Install the locked environment with `uv sync --locked`.

## Local setup

1. Create `.env` from [.env.example](.env.example) if you don't have one.
   Point `DATABASE_URI` and `REDIS_URL` to your own services. Percent-encode
   special characters in URL credentials. Keep credentials out of Git.
2. Run `uv run --locked python -c 'import secrets; print(secrets.token_urlsafe(48))'`
   twice. Set a different generated value for each JWT secret.
3. Set `CORS_ORIGINS` to the comma-separated list of allowed frontend origins.
   For local HTTP development only, set `COOKIE_SECURE=false`.
4. Check the target database before applying migrations. Start the server.

```sh
uv run --locked alembic upgrade head
uv run --locked app
```

[Interactive API docs](http://127.0.0.1:8000/docs) show all 12 authentication
routes. Redis is required for the per-IP request limit on every auth endpoint.

If registration returns 503, check Redis connectivity and run
`uv run --locked alembic current` against the API's database. An empty revision
means no migration has been applied. The initial migration `dda8ac389478`
creates `users` and `refresh_sessions`. Apply it using the upgrade command above.

## Session behavior

- Use the matching role with `/auth/register_user` or `/auth/register_owner`.
  Owner signup is public. Registration returns 202 for both new and duplicate accounts.
- Login returns the access token and user. Send the access token as a bearer
  token when managing sessions or changing a password.
- Send the HttpOnly refresh cookie to `/auth/refresh` and `/auth/logout`.
  Use credentials in browser requests. Only one refresh may run at a time per
  session, including across tabs. Reusing an older token revokes that session.
- Password changes invalidate other sessions and outstanding reset links.
  A password reset ends every session.

## Password recovery

Set `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM` and the frontend base URL `APP_URL`.
Set `SMTP_USER` and `SMTP_PASSWORD` together if the server requires login.
Remote SMTP requires STARTTLS. Remote reset links require HTTPS. For a local
SMTP capture server on loopback, set `SMTP_STARTTLS=false` if needed.

With no SMTP host, `POST /auth/forgot_password` returns 503. When enabled it
returns 202 and schedules delivery in the application process. Check error logs
for delivery failures. Restarting the server can interrupt pending deliveries.
The link targets `APP_URL/reset-password?token=…` and expires after 15 minutes.
The frontend submits `token` and `new_password` to `POST /auth/reset_password`.

## Tests

```sh
uv run --locked python -m unittest discover -v
```

For all integration tests, export `TEST_DATABASE_URI` for a separate migrated
PostgreSQL test database and `TEST_REDIS_URL` for a disposable Redis instance.
To migrate the test database, run
`DATABASE_URI="${TEST_DATABASE_URI:?}" uv run --locked alembic upgrade head`.
The concurrency test commits a uniquely named test account and removes it
during cleanup. SMTP is simulated in the automated tests.
