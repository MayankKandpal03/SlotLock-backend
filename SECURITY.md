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
| List or reject staff invitations | Only the authenticated customer's pending invitations to active venues. Rejection deletes only their selected pending membership. |
| Accept staff invitation | The invited active customer. Acceptance and rejection serialize on the venue, account and pending membership. Acceptance is limited to one venue. |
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

- Redis limits hold requests with a token bucket and backs the authentication
  limiter. An outage blocks authentication. Existing sessions can reserve
  courts while PostgreSQL is available.
- PostgreSQL serializes hold creation by court and user. Availability reads
  unexpired receipts and confirmed ranges together. The SSE stream carries
  only invalidation hints. Every refreshed read uses the caller's permissions.
- Transaction advisory locks serialize a user's retry key across operations.
  Normalized inputs include the operation and target. Success and exclusion
  conflicts commit a receipt outcome with the mutation. Validation, authorization,
  transient errors and requests rejected before mutation do not reserve a key.
- Confirmation locks the parent venue, court and receipt, checks access
  and expiry and consumes the receipt. An exclusion conflict rolls back the
  insert savepoint. The outer transaction commits the consumed receipt
  and conflict result. Other database failures roll back the transaction.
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
- Holds and readiness release read connections before Redis waits. Archival
  and closures lock the venue exclusively. They serialize with new holds and
  confirmations, which take shared locks on the same row.
- A customer who becomes staff can finish their original app hold. Existing
  receipts are backfilled using current roles. Drain holds before migration if
  precise historical ownership is needed.
