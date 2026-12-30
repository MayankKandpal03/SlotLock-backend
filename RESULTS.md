# SlotLock verification

## 2026-12-30 booking audit

All 56 tests passed on disposable PostgreSQL and Redis. Ruff, mypy, the
cleanup worker, receipt backfill, schema comparison and the migration round
trip passed. The API returned a success for all 41 documented operations,
including the event stream in Chromium. All 30 bearer-protected operations
returned 401 without a token.

Both orders of staff removal and cancellation completed without a lock
timeout. Removal first blocked the cancellation. Cancellation first saved
one refund and one retry result. With two Uvicorn workers, 12 competing
confirmations produced one 201 and eleven 409s. The same test then sent 12
cancellations and received one 200 and eleven 409s.

## 2026-12-23 booking and dashboard

All 50 tests passed against temporary PostgreSQL and Redis. The worker, receipt
backfill, full downgrade and upgrade, schema comparison, Ruff and mypy passed.
Tests include simultaneous requests across courts, hold expiry and replacement,
IST midnight, closure and archive races, ongoing bookings, staff removal,
versioned weekday and court prices, and upcoming booking pagination.

In the real Chromium race, two independent customers selected the same court
and time. One hold returned 201 and the other returned 409, with one booking
confirmed. Repeating with the temporary Redis instance stopped after login
gave the same result. The earlier results below describe the previous design.

## 2026-12-18 audit fixes

All 41 tests passed in 41.538 seconds on temporary PostgreSQL and Redis.
The API returned at least one successful response for each of the 33 OpenAPI
operations. The frontend snapshot matched the server schema. The new test
recorded zero checked-out connections during login verification, change
verification, replacement hashing and reset hashing. Ruff, mypy and the
one-shot cleanup worker passed. This run used only `alembic upgrade head`.

The sibling frontend verified a delayed hold across court changes, personal
confirmation after staff promotion, competing policy edits, and two independent
customers racing for a slot. With Redis running and again with it stopped,
exactly one confirmation succeeded. A local SMTP capture also verified real
password recovery in Chromium, including link reuse and old-password rejection.

## 2026-12-17 baseline

Local Linux run with Python 3.13.18, PostgreSQL 18.7, Redis 8.0.5 and a
loopback SMTP receiver. The test database used Asia/Kolkata to exercise
cookie and timestamp handling outside UTC. All data was temporary.

## Repeatable checks

- All 40 tests passed with no skips in 28.373 seconds. The suite exercised
  all 33 API operations and checked missing credentials on all 22 bearer
  routes. Scenarios include local email capture, role changes, timezones,
  account isolation, rate limits, policy versions and all booking channels.
  Both profile and session routes rejected incomplete bearer headers, the
  wrong authentication scheme and refresh tokens presented as access tokens.
- Alembic upgraded an empty database to `3e60c2bbcf81` and found no
  pending model changes. The receipt migration was reapplied over existing
  data. SQL found zero backfill mismatches. A full downgrade to base and
  rebuild also passed after correcting the initial enum cleanup.
- The cleanup worker exited successfully. Ruff passed for source, migrations
  and tests. Mypy passed for all 46 application files.

## Transactions

| Scenario | Observed outcome |
| --- | --- |
| Four simultaneous hold requests by one customer | One 201 and three 409 responses |
| Five confirms for the same receipt with different keys | One 201 and four 409 responses |
| Five cancellations of that booking | One 200, four 409 responses and one cancelled row with the expected refund |
| A forced database error while saving an idempotency result | Confirm left the receipt intact and no booking or key. Cancel left the booking confirmed with no refund or key. Both retries succeeded. |
| Expiry during Redis acquisition or database flush | 410, no committed receipt and no occupied Redis key |
| Simultaneous refresh or password reset | Reuse revoked the refreshed session. Only one reset succeeded and the previous sessions were invalidated. |
| Simultaneous staff acceptance at two venues | Exactly one membership was accepted |
| Cleanup while another transaction holds a receipt lock | The worker skipped the lock, deleted the expired row after release and preserved the live receipt |

## Separate two-server check

Two Uvicorn processes shared PostgreSQL and Redis. Requests went over private
Unix sockets. Twelve customers attempted the same slot. One hold succeeded,
eleven conflicted and the other process released the winning hold.

After stopping the temporary Redis server, both instances reported degraded
readiness. Refresh returned 503. Existing bearer sessions acquired 24 receipts
for the same slot. Concurrent confirmations gave **one 201 and 23 conflicts**.
SQL showed one confirmed booking, zero overlapping pairs, zero remaining
receipts and 24 idempotency records. Replaying each key preserved its outcome.

Twelve cancellation attempts by the owner and customer produced one success
and eleven conflicts. PostgreSQL recorded exactly one refund of 15,002 paise.
The slot returned to FREE. SlotLock records the refund amount only.

This was an additional local check. The [repeatable suite](README.md#automated-verification)
exercises the API in process with real services and includes an eight-receipt
outage race. Production latency, sustained throughput, real SMTP delivery
and browser behavior behind a deployment proxy remain unmeasured.
