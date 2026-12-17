# SlotLock booking backend design

The build scope in the workspace targets turf and court operators who currently take parallel bookings on paper and by phone. Every channel must converge on one exclusive court interval. Keep the existing authentication routes, role values and async FastAPI structure. See the [implementation plan](../plans/2026-12-17-slotlock-backend.md).

## Approaches

A Redis-only reservation loses its protection on expiry or failover. A PostgreSQL-only overlap constraint protects integrity but gives no advance warning during checkout. Combine advisory Redis holds with PostgreSQL exclusion, as specified. Use the existing SQLAlchemy session in each service. Introducing parallel repository and service hierarchies would duplicate small queries and obscure transaction boundaries.

## Request and data flow

- Bearer identity joins the current account and session once. Role dependencies narrow the route and services scope every protected object. The existing user role is the customer. Public owner signup grants no rights to other venues.
- The owner creates a venue with a named IANA time zone, courts with repeating same-day hours, and versioned pricing and cancellation rules. One staff account can manage one venue. Staff assignment needs the account's consent so an arbitrary owner cannot revoke a customer's access.
- The day grid enumerates real intervals in local opening hours, compares UTC ranges to live bookings and checks slot keys in one Redis read. Only exact grid slots in the future may be held. A booking takes precedence over a stale hold.
- Keep one Redis slot key for up to 300 seconds, capped at the slot start. Look up hold IDs in PostgreSQL. Persist the holder, whether the hold is personal, court, interval, price and version. A role change preserves personal checkout. Assisted checkout requires the original manager to retain venue access. The receipt survives Redis loss and serializes release and confirmation. Receipts have no exclusivity constraint. While Redis is down multiple receipts can exist. Only the confirmed booking is authoritative.
- Confirm and cancel require a caller key. Lock on caller and key, compare the operation, target and normalized input, replay a committed response or perform the mutation and insert the response in one transaction. Never replay a private response outside current access. Confirmations also take a transaction lock on the court and slot start to order competing inserts. Use half-open UTC ranges so adjacent bookings coexist. On a real overlap consume the losing hold and return a conflict. Other failures roll back. Compare the Redis owner before cleanup.
- Price per slot in integer paise. Save the quoted rule version and apply its tiers to that amount at cancellation. The booking API calculates refunds only. No real money changes hands.
- Typed failures become problem documents. Emit bounded metric labels and JSON events without URLs, credentials or customer data. Readiness depends on PostgreSQL, with a degraded Redis state. The existing auth limiter still requires Redis.

## Boundaries

Implement the MVP. Exercise the MVP with isolated services. Keep frontend and Docker outside this change. Defer load results, container builds and live deployment until infrastructure is available. Recurrence and payment collection are labeled stretch in the build scope. Record remaining operator actions and any decisions in the backend README and security notes.
