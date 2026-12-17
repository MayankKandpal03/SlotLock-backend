# SlotLock Backend Implementation Plan

> **For agentic workers:** Use Superpowers executing-plans for this inline run. The user explicitly excludes automated tests, Docker and frontend work. Checkboxes track code delivery. Runtime verification is manual through Swagger.

**Goal:** Deliver the SlotLock booking MVP across app, phone, WhatsApp and walk-in channels.

**Architecture:** Keep FastAPI dependencies, singular package names, Pydantic schemas and async SQLAlchemy services. Use pure domain functions for time and money. PostgreSQL enforces integrity and Redis limits abuse and warns about competing holds.

**Tech Stack:** Python >=3.13, FastAPI, PostgreSQL with btree_gist, psycopg, Alembic, Redis, PyYAML, Prometheus.

**Spec:** [Backend design](../specs/2026-12-17-slotlock-design.md), derived from SlotLock_ build scope.html, AGENTS.md, notes.md and the current backend.

## Global Constraints

- All paths below are relative to Backend. No new test files, automated runs, Docker changes or frontend. Keep secrets out of commits.
- Async database and Redis I/O share a request session and lifespan-managed Redis pool with bounded waits. No concurrent work on one session. Keep existing thread-based password and SMTP calls. Bounded YAML parsing may use a thread. No new process pools.
- Use typed errors, deny unsupported roles, validate offsets, keep money in paise and use local venue dates. Document manual verification in README.

## Review Focus

- Replayed keys after release, cancellation or role change must never duplicate a booking or disclose another venue's data.
- Redis outage and competing channels must still leave at most one confirmed booking.
- A delayed Redis release cannot erase another holder's slot.
- Offsets, daylight saving transitions and adjacent half-open slots must give the same grid and booking instants.
- New pricing and simultaneous cancellations must never change an earlier refund policy or pay twice.

### Task 1: Identity and session integration

- [x] Modify src/app/service/auth.py, dependencies/auth.py, route/auth.py, schema/auth.py, schema/__init__.py, core/errors.py, core/db.py, core/config.py, __init__.py and main.py under src/app. Keep the existing registration forms and use the existing account lookup for CurrentUser, CurrentSession and require_role(*roles). Publish GET /me and POST /auth/register. Review tracked paths and publish auth changes.

### Task 2: Platform and storage

- [x] Declare direct YAML and observability dependencies in pyproject.toml and uv.lock. Extend src/app/core/{errors,config}.py, schema/auth.py and main.py. Add core/observability.py and route/ops.py for sanitized JSON, request IDs, problem documents, probes and internal metrics.
- [x] Add model/{venue,booking}.py, export metadata, align alembic/env.py with the configured engine and add alembic/versions/7ac11e5b934a_booking.py after 0020de942548. Include foreign keys, scoped uniqueness, time checks, keyset indexes and the partial GiST constraint.

### Task 3: Venues and policies

- [x] Create schema/{venue,rules}.py, domain/rules.py and service/{venue,rules}.py. Implement venue and court setup, staff invitation, acceptance and owner revocation, keyset list and detail, and immutable YAML publication serialized on the venue. Expose route/venue.py. Reject malformed policies and return versioned decisions.
- [x] Add schema/common.py and service/pagination.py for bounded IDs and opaque (created_at, id) cursors. Register venue routes.

### Task 4: Availability and holds

- [x] Add domain/slots.py, schema/hold.py, service/{hold,availability}.py, infra/holds.py and route/hold.py. Share grid construction and pricing. Check PostgreSQL for bookings, use Redis Lua for the shared bucket, atomic acquisition and conditional release. Handle unavailable Redis and stale releases. Wire to main.py.

### Task 5: Bookings

- [x] Add schema/booking.py, service/{booking,idempotency}.py and route/booking.py. Implement key locks, replay, ownership checks, scoped reads, filtered pagination, hold consumption, exclusion conflict handling and locked cancellation using the original policy. Preserve confirmed hold IDs using alembic/versions/81b5742f73c6_booking_hold.py to distinguish repeat confirmation from expiry. Register routes and document request headers.

### Task 6: Operations and handoff

- [x] Add expired receipt cleanup, static CI and operational alert rules. Update README.md, SECURITY.md, workspace notes and progress. Inspect migration and router wiring, inspect diffs for sensitive material, commit and publish. Leave live migration and Swagger verification to the operator.
