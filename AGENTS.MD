# Backend instructions

Read ../AGENTS.md first, including the response format and one-file cadence. Use Ponytail at every step. When this folder is cloned alone, provide the shared SlotLock documents in the workspace before implementing cross-project behavior.

Keep the import root at src. The app entry is app.main:app. Place SQLAlchemy 2 models in src/app/models, Pydantic input/output schemas in schemas, transaction-owning use cases in services, and APIRouter definitions in api/v1. Keep business calculations in domain when they can run without I/O. Add an infra adapter for a real external service. Introduce a repository only for shared, complex persistence logic. Create directories when their first file is needed.

For each milestone confirm field names, types, optionality, uniqueness, defaults, ownership, role matrix, invariants, error contract and acceptance tests. Keep migrations adjacent to the model step. A changed schema needs a versioned Alembic migration with a safe rollout. Use a separate migration credential for production DDL. Pass the session explicitly. Services own commit boundaries. Never commit from helpers in a larger transaction.

Represent money in integer paise, times as timezone-aware instants, ranges as [start,end). Parameterize SQL. Enforce the court overlap rule in PostgreSQL for all booking channels. Store booking, money movement intents and idempotent results transactionally as described in ARCHITECTURE.md. Verify gateway messages against raw bytes. Deduplicate by provider event and payment ID. Redis, browser state and a UTR cannot authorize confirmation.

Keep routes thin. Scope queries by tenant and actor. Use allowlisted request fields and explicit response models. Keep secrets out of logs and responses. Use real PostgreSQL for constraint/race tests and a separate Redis instance for integration tests. The starter test command is in ../README.md. Use Alembic, request IDs, problem+json, metrics and a persistent worker when the milestone introduces the corresponding responsibility.
