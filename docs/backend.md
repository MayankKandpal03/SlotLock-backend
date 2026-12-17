# Backend file guide

The API starts at `src/app/main.py`. Read the [Swagger walkthrough](../README.md)
for inputs and status codes and [security notes](../SECURITY.md) for trust boundaries.
Paths in this table are relative to `src/app/`.

| File | Responsibility |
| --- | --- |
| `__init__.py` | Development entry point. Disables raw access logging. |
| `main.py` | FastAPI, Redis lifespan, database cleanup, CORS, shared error schemas, request instrumentation and all six routers. |
| `core/config.py` | Validated settings, including metrics access and bucket capacity and refill. |
| `core/db.py` | Async engine, session factory and rollback on request exit. |
| `core/errors.py` | Typed service exceptions, safe validation errors, problem documents and retry headers. |
| `core/observability.py` | JSON context, correlation IDs, counters and latency histogram. |
| `dependencies/auth.py` | Cached request identity, CurrentSession, CurrentUser, role factory, auth rate and origin checks. |
| `service/auth.py` | Current session and account lookup, registration conflicts, issuance, rotation and revocation. |
| `service/password.py` | Existing reset and password behavior, now using safe structured error logging. |
| `schema/auth.py`, `schema/__init__.py` | AccessTokenResponse export, account and error payloads. |
| `route/auth.py` | Original 12 endpoints, unified signup and bearer profile. Typed cookie options. |
| `model/__init__.py` | Imports all ORM mappings for Alembic. |
| `model/venue.py` | Venue, Court, VenueStaff and Ruleset. Acceptance and version uniqueness are enforced by PostgreSQL. |
| `model/booking.py` | HoldReceipt, Booking, IdempotencyKey, channel/status values, finite range helper, composite FKs and exclusion constraint. |
| `schema/common.py`, `service/pagination.py` | Bounded identifiers, inputs, local dates, page parameters and descending cursor comparison. |
| `schema/venue.py`, `service/venue.py` | Court hours and venue input validation, ownership, catalog, staff invitation, acceptance and revocation. Venue zones must also be recognized by PostgreSQL. |
| `schema/rules.py`, `service/rules.py` | Safe bounded YAML loading, typed pricing and refund tiers, immutable publication and version reads. |
| `domain/__init__.py`, `domain/rules.py` | Pure pricing and refund logic, independent of Redis or PostgreSQL. |
| `route/venue.py` | Catalog, management, staff and rules endpoints with role dependencies and a sample policy. |
| `domain/slots.py` | Build UTC intervals from local calendar boundaries. At repeated hours open at the earlier instant and close at the later one. Advance nonexistent boundaries to the next real minute. |
| `schema/hold.py`, `route/hold.py` | Offset-aware hold input, quote and grid output, day grid and release endpoints. |
| `infra/__init__.py`, `infra/holds.py` | Redis Lua operations, expiry, fail-open counter reporting and batched day-grid reads. |
| `service/availability.py` | Merge ordered confirmed ranges and held start times with current local pricing. |
| `service/hold.py` | Enforce exact future slot alignment, freeze quote, lock receipts and release safely. |
| `schema/booking.py`, `route/booking.py` | Channel-specific input, filters, booking responses and required Idempotency-Key on confirm and cancel. |
| `service/idempotency.py` | Nonblocking PostgreSQL transaction lock and per-user response persistence. |
| `service/booking.py` | Booking scope, row locks, exclusion conflict handling, original-policy refunds and replay. |
| `route/ops.py` | Health, readiness and protected Prometheus exposition. |
| `worker.py` | Periodic one-shot cleanup of expired receipts using small skip-locked batches. |

Outside the package, `alembic/env.py` uses registered metadata and the shared
engine, avoiding URL interpolation. The [README](../README.md) lists both new
revisions. `pyproject.toml` and `uv.lock` declare and pin runtime and development
dependencies. `.github/workflows/backend.yml` defines static analysis.
`ops/alerts.yml` contains Prometheus error and conflict alerts.
