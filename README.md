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
uv run --locked dev
```

[Interactive API docs](http://127.0.0.1:8000/docs) include the account and authentication routes.
Include the Swagger origin (e.g. http://127.0.0.1:8000) in CORS_ORIGINS for login, refresh and logout. Redis is required for the per-IP request limit on every auth endpoint.

If registration returns 503, check Redis connectivity and run
`uv run --locked alembic current` against the API's database. An empty revision
means no migration has been applied. The initial migration `0020de942548`
creates `users` and `refresh_sessions`. Apply it using the upgrade command above.

## Session behavior

- Use the matching role with `/auth/register_user` or `/auth/register_owner`.
  Owner signup is public. The two role-specific routes return 202. The combined
  /auth/register uses the same fields and returns 201. Duplicate email or username
  returns 409 on all three. Staff cannot self-register. Use GET /me to see the current role.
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
