# Security and consistency

## Credentials and identity

Keep runtime settings outside Git. Generate independent random signing keys
and a separate metrics credential. Use TLS and secure cookies, restrict
browser origins, disable reload outside development and prevent proxy access
logs from capturing session or hold IDs, query values or credentials.
Run Uvicorn with `--no-access-log`. Trust forwarded client addresses only
from configured proxies. Protect Swagger and metrics at the network boundary.

Bearer verification requires the access signature, typed claims, matching
subject and session ID, active account, idle deadline and absolute deadline.
Roles come from PostgreSQL on each request. Refresh rotation locks its session
through commit. Refresh replay revokes that login. Argon2 and SMTP retain
their existing thread-based helpers. Owner registration is public.
Duplicate signup now returns 409, which exposes whether an email or username
is already in use. Apply the auth rate limit and consider this disclosure when
choosing a deployment policy.

## Resource scope

| Action | Enforcement |
| --- | --- |
| Profile and public venue catalog | Any live identity |
| Create venue, court, staff invitation or policy | Owner role. Existing venue must belong to that owner. |
| Accept staff invitation | The invited active customer. Acceptance is atomic and limited to one venue. |
| Withdraw an invitation or remove staff | Only the venue owner. Pending invitations at other venues grant no rights. Removing accepted staff restores the customer role. |
| Read policies | Venue owner or accepted staff |
| Customer confirmation | Own receipt and app channel only |
| Assisted confirmation | Venue owner or accepted staff. Only the original manager with live permission may use an assisted hold. A personal hold remains tied to its customer on the app channel. |
| Booking list, detail, cancellation and replay | Personal booking or management rights at that venue. An offline phone number never establishes account ownership. |

Customer phone numbers and cached responses are private data. Restrict
database and backup access. Set a retention policy before deployment.
No automatic idempotency-key deletion is enabled, so old successful retries
remain stable. The cleanup worker only deletes expired hold receipts.

## Failure model

- Redis uses bounded calls and no automatic write retries. Acquisition uses
  a single expiring SET NX on court and start. Release compares the UUID before removing the slot.
  The bucket uses Redis time across replicas. Failure logs and increments a
  counter. Already authenticated bookings can continue without Redis. The
  existing authentication limiter fails closed when Redis is unavailable.
- A receipt is a single-use quote. Redis failure may leave several valid quotes
  for a slot. A stale cache entry can temporarily hide a free slot until TTL.
  The grid is advisory. A confirmed range in PostgreSQL always takes precedence.
- Transaction advisory locks serialize a user's retry key across operations.
  Normalized inputs include the operation and target. Success and exclusion
  conflicts commit a receipt outcome with the mutation. Validation, authorization,
  transient errors and requests rejected before mutation do not reserve a key.
- Confirmation locks and consumes the hold. A second, two-integer
  transaction lock orders inserts for the same court and start across
  different outage receipts. This avoids an exclusion-index deadlock
  without relying on a lock to enforce integrity. An exclusion conflict rolls back
  only the insert savepoint. The outer transaction commits the consumed receipt
  and conflict result. Redis cleanup follows commit. Other database failures
  roll back and leave the receipt usable until expiry.
- The GiST exclusion constraint covers confirmed, half-open ranges for the
  same court. Cancellation rechecks scope and status under a row lock. It
  applies the saved version, records one refund and releases the range in
  the same commit. No payment provider is called.
- Request logs use route templates, status and request IDs. Use opaque
  X-Request-ID values without personal information. Error messages omit
  exception text and raw field inputs. Clients should read problem status,
  detail and request_id. Validation failures can include safe field errors.

## Review safeguards

- Startup rejects algorithms other than HS256, identical signing keys and
  keys shorter than 32 characters after trimming. Generate each independently.
- Limit active Argon2 calls to two per server process. Waiting longer than ten
  seconds yields 503. The worker thread owns the permit until hashing returns,
  even if the caller disconnects. Budget memory across all server processes.
- Refresh cookie deadlines are converted to UTC, including when the absolute
  session deadline wins. Account resets and bearer revocations clear only
  matching signed cookies. A single-session deletion also matches the session ID.
- Reject ambiguous YAML numbers before loading, including octal-looking prices.
  Only known validation messages are exposed for model-level input errors.
- Holds, availability and readiness return read connections before Redis waits.
  A bucket outage skips acquisition. The database rechecks confirmed ranges, and the
  service checks expiry before and after the receipt insert. On rollback
  compare and remove the acquired key. No reverse Redis lookup is required.
- A customer who becomes staff can finish their original app hold. Existing
  receipts are backfilled using current roles. Drain holds before migration if
  precise historical ownership is needed.
