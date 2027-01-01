# SlotLock backend

The FastAPI app uses Python 3.13+, uv, PostgreSQL and Redis. Run commands from
`Backend/`. Install the locked environment with `uv sync --locked`.

## Local setup

1. Create `.env` from [.env.example](.env.example) if you don't have one.
   Point `DATABASE_URI` and `REDIS_URL` to your own services. Percent-encode
   special characters in URL credentials. Keep credentials out of Git.
2. Run `uv run --locked python -c 'import secrets; print(secrets.token_urlsafe(48))'`
   twice. HS256 requires two distinct secrets with at least 32 characters each.
3. Set `CORS_ORIGINS` to the comma-separated list of allowed frontend origins.
   For local HTTP development only, set `COOKIE_SECURE=false`.
4. Check the target database before applying migrations. Start the server.

```sh
uv run --locked alembic upgrade head
uv run --locked dev
```

[Interactive API docs](http://127.0.0.1:8000/docs) include the account and authentication routes.
Include the Swagger origin (e.g. http://127.0.0.1:8000) in CORS_ORIGINS for login, refresh and logout. Redis is required for the per-IP request limit on every auth endpoint.

Check `curl -fsS --max-time 10 http://localhost:8000/readyz` before signing in.
Both `postgres` and `redis` should be `ok`. Redis outages return HTTP 200 with
`redis: degraded` so authenticated bookings can still reach PostgreSQL.
Authentication endpoints return 503 in that state. If you already have the
local Docker container named `slotlock-redis`, start it with
`docker start slotlock-redis` and confirm `docker exec slotlock-redis redis-cli ping`
returns `PONG`. Check the configured Redis URL and repeat the readiness check.
For an existing local development container, `docker update --restart unless-stopped slotlock-redis`
keeps it running across Docker restarts while respecting manual stops.
Restore the previous default with `docker update --restart no slotlock-redis`.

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

## Docker on Railway

Use the root of the `slotlock-backend` branch. The [Dockerfile](Dockerfile)
builds the locked Python 3.13 environment and includes the migration scripts.
Configure these settings on the **API service**.

| Setting | Value |
| --- | --- |
| Builder and path | Dockerfile at the repository root |
| Custom build command | Leave empty |
| Pre-deploy command | `alembic upgrade head` |
| Custom start command | Leave empty. Clear any previous Railpack override. |
| Healthcheck path | `/readyz` |
| Port | Railway's `PORT`, default `8000`. Match the domain's target port. |

Supply the runtime variables from [the example](.env.example) in Railway.
Use private PostgreSQL and Redis URLs, distinct signing keys and
`COOKIE_SECURE=true`. Set `APP_URL` and `CORS_ORIGINS` to the exact HTTPS
frontend origin without a trailing slash. The image sets its own Python path.

Behind a proxy, set [`FORWARDED_ALLOW_IPS`](https://www.uvicorn.org/settings/#http)
to a comma-separated list of verified proxy IPs or dedicated proxy subnets.
Uvicorn trusts loopback by default. For a separate Caddy container, include
its address on the API network. Avoid `*` on a public API. Sign in from two
different networks and compare the `ip` fields returned by authenticated
`GET /auth/sessions`. If both show the proxy address, they share a sign-in
rate limit.

Read [Migrations](#migrations) before upgrading an existing database.
Railway runs the [pre-deploy command](https://docs.railway.com/deployments/pre-deploy-command)
in a separate container. An error blocks that deployment. The [image command](https://docs.railway.com/deployments/start-command)
starts Uvicorn with `app.main:app` on `0.0.0.0` and the selected port.
Restarting or scaling the API does not run migrations. Check the response
body at `/readyz` for both `postgres` and `redis` reporting `ok`.

For a local Docker check, point a private env file at a disposable database
and Redis reachable from the container. The example below assumes both
services are on an existing `slotlock` Docker network.

```sh
docker build -t slotlock-api .
docker run --rm --network slotlock --env-file .env.docker slotlock-api alembic upgrade head
docker run --rm --network slotlock --name backend --env-file .env.docker -e PORT=8000 -p 127.0.0.1:8000:8000 slotlock-api
```

## Migrations

Use PostgreSQL 13+ with the ability to install `btree_gist` or ask the database
operator to install it first. Run migrations before serving requests.
The revision chain in **this checkout** is:

| Revision | Changes |
| --- | --- |
| `0020de942548` | Existing users and refresh sessions |
| `7ac11e5b934a` | Venues, courts, venue staff, versioned policies, hold receipts, bookings and idempotency keys. Adds the partial GiST exclusion constraint and pagination indexes. |
| `81b5742f73c6` | Unique originating hold UUID on bookings, including cancelled bookings. Assigns synthetic IDs to any rows predating this column. |
| `3e60c2bbcf81` | Records whether the hold was created as a customer. Existing receipts use the holder’s current role. |
| `43d80d736ca1` | Standardize venue schedules to Asia/Kolkata, keep booking instants and index expiring holds. |
| `d8a6bf957022` | Archive venues and courts, enforce names among active listings and store closures. |

For the December 23 upgrade, stop all old API workers and wait five minutes for legacy holds to expire. Run `alembic upgrade head` before starting the new API. A downgrade cannot restore previous timezone labels or archived state and may fail if an archived name was reused. Take a backup before migrating.

If a previous database reports a different initial revision (older notes mention
`dda8ac389478`), reconcile its migration history and schema before upgrading.
Do not blindly stamp a database. The booking downgrade removes booking data.
Back up first. No migration runs automatically at application startup.

## Architecture

```mermaid
flowchart LR
  Client --> API[FastAPI routes]
  API --> Auth[Bearer identity and roles]
  Auth --> PG[(PostgreSQL)]
  API --> Services[Venue, rules, hold and booking services]
  Services --> Domain[Local slots and money decisions]
  Services --> PG
  Services --> Redis[(Redis rate limiting)]
  PG -->|NOTIFY on commit| API
  API -->|SSE| Client
  Worker[Scheduled receipt cleanup] --> PG
```

The [design](docs/superpowers/specs/2026-12-17-slotlock-design.md) records the
storage tradeoffs. The [plan](docs/superpowers/plans/2026-12-17-slotlock-backend.md)
tracks the implementation. See the [file guide](docs/backend.md) and
[security notes](SECURITY.md) for transaction and authorization details.

## Swagger walkthrough

Open `/docs`. Use separate browser profiles for simultaneous logins so the
refresh cookie stays with the correct account. The examples below use the
existing registration roles `owner` and `user` (customer). The profile ID
comes from `GET /me`. Supply the access token in **Authorize → HTTPBearer**.

1. Register and log in as an owner. Use `POST /venues` with name and address.
   The server uses `Asia/Kolkata` for every venue. Note the returned ID.
2. Call `POST /venues/{venue_id}/courts` with a name, sport, `slot_minutes`
   of 60, `opens_at` of `06:00` and `closes_at` of `23:00`. Opening and
   closing times are local to the same day. Only complete slots are offered.
3. Publish the following example as **raw YAML** with
   `POST /venues/{venue_id}/rules`. A venue without a policy returns 409 on
   availability and holds. The example is never silently assigned. Use plain
   decimal integers without leading zeros for prices, hours and percentages.

```yaml
pricing:
  base_paise: 80000
  weekday_paise: {sat: 100000, sun: 100000}
  windows:
    - {days: [fri], from: "18:00", to: "22:00", multiplier: 1.25}
    - {days: [sat, sun], from: "18:00", to: "22:00", multiplier: 1.5}
cancellation:
  refund_tiers:
    - {hours_before: 24, refund_pct: 100}
    - {hours_before: 6, refund_pct: 50}
    - {hours_before: 0, refund_pct: 0}
```

4. Use `GET /venues/{venue_id}/rules` for the latest policy or pass
   `version` to inspect history. Posting another policy creates the next
   version. Optionally include a top-level integer `version` equal to the
   next version to reject publication races. Peak windows include their
   start and exclude their end. Amounts round half up to whole paise.
5. As a customer, browse `GET /venues`, `GET /venues/{venue_id}` and
   `GET /courts/{court_id}/availability?date=YYYY-MM-DD` for a future local
   date. Copy the start and end of one FREE slot, including the offsets, to
   `POST /holds` with its `court_id`. The quote lasts at most five minutes
   and expires at the start if sooner. Release early with `DELETE /holds/{hold_id}`.
6. Use `POST /confirm` with a fresh `Idempotency-Key` (a UUID works), the
   returned `hold_id` and channel `app`. Omit customer name and phone. A
   successful retry with the same key and input returns the original 201.
   A changed request returns 422, an in-flight key or taken slot 409, and
   an expired or released hold 410.
7. For assisted bookings the owner invites an existing customer via
   `POST /venues/{venue_id}/staff` with `user_id`. Customers list their
   pending invitations with `GET /venues/staff/invitations` (venue ID, name
   and address). Use `POST /venues/{venue_id}/staff/reject` to decline
   one invitation (204). The owner may invite the customer again.
   Use `POST /venues/{venue_id}/staff/accept` to join one venue and verify
   the role with `GET /me`. Other invitations remain pending until withdrawn,
   archived or answered after returning to the customer role.
   Staff or the owner can hold at that venue and confirm with `call`,
   `whatsapp` or `walkin`, plus `customer_name` and `customer_phone`.
   A manager completing a customer's own hold must keep the app channel.
   The owner can withdraw a pending invitation or revoke membership with
   `DELETE /venues/{venue_id}/staff/{user_id}`. An accepted staff member
   returns to the customer role on their next request.
8. Inspect `GET /bookings` with optional venue_id, court_id, IST date,
   status (CONFIRMED or CANCELLED) and period (upcoming or past).
   Use `mine=true` to list only the signed-in account's personal bookings,
   including those made before accepting a staff invitation at another venue.
   Upcoming includes ongoing bookings and sorts by slot start before pagination.
   Both lists accept limit and cursor.
   Pass next_cursor back with the same filters. Detail is available at
   `GET /bookings/{booking_id}`. Unauthorized detail requests return 404.
9. Publish a different policy, then use `POST /bookings/{booking_id}/cancel`
   with a **new** key before the start time. The original policy determines
   the refund. The slot should become free. The service records the amount
   without transferring funds. Replaying the confirm key still returns its
   original snapshot, including its timestamp offsets, if access still holds.
   A cancellation that waited for the booking row rechecks staff membership
   before calculating a refund. Revoked access returns 404. Read detail for
   the current state.

## Booking and dashboard operations

- The weekday price overrides `base_paise`. A matching multiplier applies once to the start time in IST. Pricing windows must not overlap on the same day. Existing single `peak` rules continue to work. The optional `pricing.courts` list contains complete schedules with an active `court_id`, `base_paise` and optional weekday prices and windows. Court schedules replace venue defaults. Existing holds and bookings retain the quoted price and rule version.
- `GET /holds` returns only the caller’s unexpired reservations. A customer gets one active personal hold across courts. Staff can keep separate assisted holds. PostgreSQL protects both holds and bookings even when the Redis limiter is unavailable.
- `GET /events` is an authenticated server-sent event stream. Forward the Authorization header and disable proxy buffering. One listener per API process needs a persistent PostgreSQL connection. Use a session-capable connection for LISTEN. Each data line contains a venue and court ID separated by a comma. Zero stands for all in scope. Subscribe to `hold`, `booking`, `my-hold` and `my-booking` as well as unnamed refresh events. The server selects the `my-` prefix per session. Refresh on reconnect and check active holds at expiry.
- Owners can list staff and invitations with `GET /venues/{id}/staff`. Remove access or withdraw an invitation with `DELETE /venues/{id}/staff/{user_id}`.
- Owners use `GET` and `POST /venues/{id}/closures`. An empty JSON object pauses the venue indefinitely. Supply `court_id` to pause one court. For a scheduled closure send an explicit court ID or `"court_id": null` for all courts, plus ISO `start` and `end` timestamps with offsets and years 2–9998. An overlap blocks new holds. Existing holds may still confirm. `DELETE /venues/{id}/closures/{closure_id}` removes the restriction.
- Owner-only `DELETE /venues/{id}` and `DELETE /venues/{id}/courts/{court_id}` archive active listings. Active holds and unfinished confirmed bookings return 409. Archiving a venue removes its staff assignments and invitations. Booking views can request the original names with `GET /venues/{id}?history=true`.

### Reviewing old closure dates

On databases that accepted earlier timestamp formats, this read-only check
lists records near the date limits. Check the instants with the owner before
removing a closure by ID. The application leaves existing dates unchanged.

```sql
SELECT venue_id, id, court_id, start AT TIME ZONE 'UTC' AS start_utc,
       "end" AT TIME ZONE 'UTC' AS end_utc
FROM closures
WHERE start < TIMESTAMPTZ '0002-01-01 00:00:00+00'
   OR "end" >= TIMESTAMPTZ '9999-01-01 00:00:00+00';
```

## Operations

| Path or command | Behavior |
| --- | --- |
| `GET /healthz` | Public process health |
| `GET /readyz` | PostgreSQL query failure returns 503. Redis failure reports degraded with 200. |
| `GET /metrics` | Set a separate random `METRICS_TOKEN` of at least 32 characters and use the X-Metrics-Token API key in Swagger. Disabled access returns 403. |
| `uv run --locked python -m app.worker` | One-shot expired receipt cleanup. Schedule periodically, e.g. every five minutes. Expiry checks work independently of the job. |

Use `HOLD_BUCKET_CAPACITY` (default 5) and `HOLD_REFILL_SECONDS` (default 12
per token) to tune the shared Redis limiter. On 429 respect Retry-After.
Use the existing Redis and DB timeout settings. Keep clocks synchronized.
HTTP responses carry X-Request-ID. The Prometheus series include
`slotlock_requests_total` by route and status (including 409 and 429),
`slotlock_request_seconds`, `slotlock_holds_total`, `slotlock_confirms_total`
and `slotlock_redis_failures_total`. Scrape one process per instance.
Load [ops/alerts.yml](ops/alerts.yml) into Prometheus and tune the example
thresholds against traffic. The Redis alert uses failures recorded by
regular `GET /readyz` probes. Monitor the response body as part of the probe.

## Automated verification

Run as a regular user on Linux with a PostgreSQL server installation, including
`pg_config`, `psql` and `btree_gist`, plus `redis-server` and `redis-cli` on PATH.

```sh
uv run --locked bash tests/run.sh
```

The runner creates temporary PostgreSQL and Redis instances on private Unix
sockets. It starts the app with fresh credentials outside the checkout. Email
is captured on loopback. No developer database, Redis keys or SMTP credentials
are needed. It upgrades from scratch, checks ORM metadata, runs the API and
transaction tests and invokes the worker. It verifies the receipt backfill on
existing rows, then downgrades to base and rebuilds the schema. CI runs the suite,
Ruff and mypy on pull requests and pushes to `slotlock-backend` and `main`.
See the [test map](docs/backend.md#verification) and
[transaction and concurrency results](RESULTS.md).

Use the Swagger walkthrough to check your deployed origins, cookies and service
configuration. Load measurements, container publishing and VPS deployment
remain separate. Recurrence and UPI advances are stretch features.
