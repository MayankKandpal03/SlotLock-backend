# Backend file guide

The API starts at `src/app/main.py`. Read the [Swagger walkthrough](../README.md)
for inputs and status codes and [security notes](../SECURITY.md) for trust boundaries.
Paths in this table are relative to `src/app/`.

| File | Responsibility |
| --- | --- |
| `__init__.py` | Development entry point. Disables raw access logging. |
| `main.py` | FastAPI, Redis lifespan, database cleanup, CORS, shared error schemas, request instrumentation and API routers. |
| `core/config.py` | Validated settings, including metrics access and bucket capacity and refill. |
| `core/security.py` | JWT helpers and bounded password hashing and verification in worker threads. |
| `core/db.py` | Async engine, session factory and rollback on request exit. |
| `core/errors.py` | Typed service exceptions, safe validation errors, problem documents and retry headers. |
| `core/observability.py` | JSON context, correlation IDs, counters and latency histogram. |
| `dependencies/auth.py` | Shared bearer identity, `CurrentSession`, `CurrentUser`, `require_roles(*allowed_roles)`, auth rate and origin checks. |
| `service/auth.py` | Current session and account lookup, registration conflicts, issuance, rotation and revocation. |
| `service/password.py` | Existing reset and password behavior, now using safe structured error logging. |
| `schema/auth.py`, `schema/__init__.py` | AccessTokenResponse export, account and error payloads. |
| `route/auth.py` | Original 12 endpoints, unified signup and bearer profile. Typed cookie options. |
| `model/__init__.py` | Imports all ORM mappings for Alembic. |
| `model/venue.py` | Venue, Court, Closure, VenueStaff and Ruleset. Acceptance and version uniqueness are enforced by PostgreSQL. |
| `model/booking.py` | HoldReceipt, Booking, IdempotencyKey, channel/status values, finite range helper, composite FKs and exclusion constraint. |
| `schema/common.py`, `service/pagination.py` | Bounded identifiers, inputs, local dates, page parameters and cursor comparisons by creation time or upcoming slot start. |
| `schema/venue.py`, `service/venue.py` | IST scheduling, ownership, catalog, archive checks, closures, staff directory and membership. |
| `schema/rules.py`, `service/rules.py` | Safe bounded YAML loading, typed pricing and refund tiers, immutable publication and version reads. |
| `domain/__init__.py`, `domain/rules.py` | Pure pricing and refund logic, independent of Redis or PostgreSQL. |
| `route/venue.py` | Catalog, management, staff and rules endpoints with role dependencies and a sample policy. |
| `domain/slots.py` | Build UTC intervals from local calendar boundaries. At repeated hours open at the earlier instant and close at the later one. Advance nonexistent boundaries to the next real minute. |
| `schema/hold.py`, `route/hold.py` | Offset-aware hold input, quote and grid output, day grid and release endpoints. |
| `infra/__init__.py`, `infra/holds.py` | Redis token bucket and failure reporting. |
| `service/availability.py` | Read holds and confirmations in one statement, then combine them with closures and IST prices. |
| `infra/realtime.py`, `route/events.py` | PostgreSQL notifications and authenticated SSE. |
| `service/hold.py` | Lock the court and account, enforce one personal hold, freeze the quote, list current holds and release receipts. |
| `schema/booking.py`, `route/booking.py` | Channel-specific input, filters, booking responses and required Idempotency-Key on confirm and cancel. |
| `service/idempotency.py` | Nonblocking PostgreSQL transaction lock and per-user response persistence. |
| `service/booking.py` | Booking scope, row locks, exclusion conflict handling, original-policy refunds and replay. |
| `route/ops.py` | Health, readiness and protected Prometheus exposition. |
| `worker.py` | Periodic one-shot cleanup of expired receipts using small skip-locked batches. |

Outside the package, `alembic/env.py` uses registered metadata and the shared
engine, avoiding URL interpolation. The [README](../README.md) lists all
revisions. `pyproject.toml` and `uv.lock` declare and pin runtime and development
dependencies. `.github/workflows/backend.yml` runs static analysis and integration tests.
`ops/alerts.yml` contains Prometheus alerts for Redis readiness failures, server errors and booking conflicts.

## Protected routes

`GET /me` takes `CurrentUser`. Session-management endpoints take `CurrentSession`.
Both depend on the same bearer check and live account and session lookup.
Missing or invalid access credentials return 401 with a Bearer challenge.
Swagger uses HTTPBearer because `POST /auth/login` accepts JSON.

In `route/venue.py`, `Depends(require_roles(UserRole.OWNER, UserRole.STAFF))`
returns the authenticated user for a permitted role. Other roles receive 403.
The service checks ownership or accepted membership for the requested venue.

## Review notes

- Authentication normalizes cookie deadlines, checks the cookie owner on
  revocation and reset, and uses the shared no-store middleware. Configuration
  and password limits are described in [security](../SECURITY.md#review-safeguards).
- Login, password change and reset end their read transactions before waiting
  for password operations. The session preserves loaded values on commit.
  Before writing, the service locks the account and checks the original hash
  or reset digest again. Password changes also recheck the live session.
- Validation rejects implicit nondecimal YAML numbers before constructing a
  policy. The central handler exposes fixed messages for court hours, hold
  intervals and channel contacts without returning submitted values.
- PostgreSQL stores the quote and its original purpose. Migration
  `3e60c2bbcf81_personal_holds.py` adds the required `is_personal` flag.
  Staff promotion preserves outstanding personal holds. Assisted requests
  require current access. `Booking.start` and `Booking.end` expose the range for
  attribute-based response validation. Booking audit timestamps use UTC for
  new writes and reads. Older idempotency records retain their saved offsets.
- The availability query checks live PostgreSQL receipts and confirmed bookings
  together. Redis limits hold attempts. Losing Redis cannot create duplicate
  reservations. The database publishes venue and court identifiers on commit.
- The downgrade in `0020de942548_initial_migration.py` removes the PostgreSQL
  role type after dropping users. A clean rebuild can recreate it.

## Verification

| File | Checks |
| --- | --- |
| `tests/__init__.py` | Refuse to load tests against unisolated database and Redis URLs |
| `tests/run.sh` | Private services, worker process, migration backfill against existing rows, rebuild and teardown |
| `tests/support.py` | Per-test application lifespan, HTTP clients and independent accounts and venues |
| `tests/test_auth.py` | Registration, token rotation, session revocation, reset mail, credential checks and hashing bounds |
| `tests/test_venue.py` | Access, staff races, pricing history, local time boundaries, validation, OpenAPI and operations |
| `tests/test_booking.py` | App and assisted bookings, rollback, retries, exclusion, Redis outage, expiry and worker locking |
| `tests/test_dashboard.py` | Staff directory, pauses, archive races and pricing overrides |

See [local verification results](../RESULTS.md) for the observed database outcomes.
