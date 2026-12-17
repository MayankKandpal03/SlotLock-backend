# SlotLock Backend Implementation Plan

> **For agentic workers:** Use Superpowers executing-plans for this inline run. The follow-up includes automated verification of the original delivery.

**Goal:** Deliver the SlotLock booking MVP across app, phone, WhatsApp and walk-in channels.

**Architecture:** Keep FastAPI dependencies, singular package names, Pydantic schemas and async SQLAlchemy services. Use pure domain functions for time and money. PostgreSQL enforces integrity and Redis limits abuse and warns about competing holds.

**Tech Stack:** Python >=3.13, FastAPI, PostgreSQL with btree_gist, psycopg, Alembic, Redis, PyYAML, Prometheus.

**Spec:** [Backend design](../specs/2026-12-17-slotlock-design.md), derived from SlotLock_ build scope.html, AGENTS.md, notes.md and the current backend.

## Global Constraints

- All paths below are relative to Backend. Keep Docker changes and frontend out of scope. Keep secrets out of commits.
- Async database and Redis I/O share a request session and lifespan-managed Redis pool with bounded waits. No concurrent work on one session. Keep existing thread-based password and SMTP calls. Bounded YAML parsing may use a thread. No new process pools.
- Use typed errors, deny unsupported roles, validate offsets, keep money in paise and use local venue dates. Document manual verification in README.

## Review Focus

- Replayed keys after release, cancellation or role change must never duplicate a booking or disclose another venue's data.
- Redis outage and competing channels must still leave at most one confirmed booking.
- A delayed Redis release cannot erase another holder's slot.
- Offsets, daylight saving transitions and adjacent half-open slots must give the same grid and booking instants.
- New pricing and simultaneous cancellations must never change an earlier refund policy or pay twice.

### Task 1: Identity and session integration

- [x] Under src/app, modify service/auth.py, dependencies/auth.py, route/auth.py, schema/auth.py, schema/__init__.py, core/errors.py, core/db.py, core/config.py, __init__.py and main.py. Keep the existing registration forms and use the existing account lookup for CurrentUser, CurrentSession and require_roles(*allowed_roles). Publish GET /me and POST /auth/register. Review tracked paths and publish auth changes.

### Task 2: Platform and storage

- [x] Declare direct YAML and observability dependencies in pyproject.toml and uv.lock. Extend src/app/core/{errors,config}.py, schema/auth.py and main.py. Add core/observability.py and route/ops.py for sanitized JSON, request IDs, problem documents, probes and internal metrics.
- [x] Add model/{venue,booking}.py, export metadata, align alembic/env.py with the configured engine and add alembic/versions/7ac11e5b934a_booking.py after 0020de942548. Include foreign keys, scoped uniqueness, time checks, keyset indexes and the partial GiST constraint.

### Task 3: Venues and policies

- [x] Create schema/{venue,rules}.py, domain/rules.py and service/{venue,rules}.py. Implement venue and court setup, staff invitation, acceptance and owner revocation, keyset list and detail, and immutable YAML publication serialized on the venue. Expose route/venue.py. Reject malformed policies and return versioned decisions.
- [x] Add schema/common.py and service/pagination.py for bounded IDs and opaque (created_at, id) cursors. Register venue routes.

### Task 4: Availability and holds

- [x] Add domain/slots.py, schema/hold.py, service/{hold,availability}.py, infra/holds.py and route/hold.py. Share grid construction and pricing. Check PostgreSQL for bookings, use Redis Lua for the shared bucket and conditional release. Acquire with SET NX PX. Handle unavailable Redis and stale releases. Wire to main.py.

### Task 5: Bookings

- [x] Add schema/booking.py, service/{booking,idempotency}.py and route/booking.py. Implement key locks, replay, ownership checks, scoped reads, filtered pagination, hold consumption, exclusion conflict handling and locked cancellation using the original policy. Preserve confirmed hold IDs using alembic/versions/81b5742f73c6_booking_hold.py to distinguish repeat confirmation from expiry. Register routes and document request headers.

### Task 6: Operations and handoff

- [x] Add expired receipt cleanup, static CI and operational alert rules. Update README.md, SECURITY.md, workspace notes and progress. Inspect migration and router wiring, inspect diffs for sensitive material, commit and publish. Leave live migration and Swagger verification to the operator.

## Review status at 8ebaee2

The delivery checkboxes describe implementation only. [Review notes](../../backend.md#review-notes) and [security safeguards](../../../SECURITY.md#review-safeguards) describe the fixes in the follow-up below.

## Follow-up plan · Resolve findings 1–13

The later full-testing request supersedes the original test exclusion. Retain singular modules, explicit request schemas, domain errors and service transactions. No frontend or Docker work.

1. Harden core/config.py and core/security.py. Keep Argon2 in threads per the prior password worker decision. Bound the actual blocking calls with a two-slot semaphore and ten-second wait. Keep async database I/O and normalize cookie deadlines in service/auth.py. Scope cookie deletion in route/auth.py and service/password.py.
2. Add a personal flag to model/booking.py and an Alembic revision. Set it in service/hold.py. Use that fact to authorize confirmation in service/booking.py while checking live management access on every assisted booking. Keep the key lock, slot lock, exclusion and savepoint. Reuse attribute-based response validation.
3. Guard numeric YAML in service/rules.py. Keep bounded parsing in a thread. Use fixed validation codes in the schemas and safe messages in core/errors.py. Remove the reverse Redis entry in infra/holds.py. Avoid repeat timeouts after bucket failure and reject expired receipts before insert.
4. Update documentation. Exercise all routes, data integrity, migrations, Redis failure and simultaneous requests with independent async clients on private PostgreSQL and Redis. Use a local SMTP capture and dedicated temporary data. Run static analysis and record outcomes in the workspace notes.

## Follow-up verification · 2026-12-17

- [x] Apply the review fixes. Use UTC for new audit timestamps and preserve saved retry timestamps. Release database connections before Redis waits in availability, holds and readiness.
- [x] Apply all revisions on a private database. Verify receipt backfill with SQL. Correct the initial downgrade to drop the owned enum, then rebuild from base.
- [x] Run 40 tests against private PostgreSQL, Redis and a local SMTP receiver. Run the cleanup entry point separately. Exercise all 33 operations and cover missing credentials on all 22 bearer routes.
- [x] Check two Uvicorn processes sharing services. Stop the temporary Redis server and verify exclusion, replay and cancellation under concurrency. See [local results](../../../RESULTS.md).
- [x] Run Ruff for source, Alembic and tests, mypy for the application and Git whitespace checks. Update README, file guide, security, design, notes and assistance log.

The deployment database still needs an operator-selected migration window.
