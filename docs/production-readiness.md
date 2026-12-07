# Production readiness: phase 1

This change set is a **review candidate**, not production certification.

## Changes
- Restrict inventory mutation to admin users.
- Verify payment ownership on customer-facing reads and creation; reserve payment state changes for admins. **Do not treat admin status endpoints as trusted payment-provider webhooks.** A provider-signed callback / server-side verification is still required before real money movement.
- Serialize order cancellation with row locking and acquire stock locks in deterministic product-id order to avoid overselling on concurrent order creation.
- Validate stock mutation quantities and inventory transaction inputs.
- Reject inactive accounts and remove RBAC debug prints.
- Remove per-replica startup migrations; enforce strong production secret settings and default debug off.

## Deployment blocker
**Do not merge and deploy this patch as-is without an explicit migrations step.**
The Docker image no longer executes Alembic on app startup. A release pipeline must run `alembic upgrade head` as a one-off, serialized migration task **before** updating the ECS service. Ensure that step completes successfully, preserves rollback plans and backups, and blocks deployment on failure.

## Remaining blockers / next phases
1. Run a real PostgreSQL integration test suite, including simultaneous purchases for the last unit and competing cancellation requests.
2. Add idempotency keys for order/payment creation, database unique constraints, and replay-safe payment processing.
3. Replace public payment-status mutation routes with signed provider callbacks and server-authoritative verification; restrict staff operations separately.
4. Use conditional database stock updates or explicit locks across *all* inventory write paths, including adjustments and admin product edits. Inventory adjustments currently remain a concurrency risk.
5. Add optimistic versioning / transition rules around orders and payments, and test refunds, cancellation, and state-machine invariants.
6. Harden deployment with an explicit migration stage, automated test gates before deployment, immutable image digests, rollback procedure, and environment-specific secret management.
7. Add structured tracing/logging, request IDs, readiness checks against DB, metrics, error budget alerts, and load testing.
8. Audit dependencies and configuration, validate CORS, add rate limiting, rotate credentials, and run secret scanning.

## Review and verification
Changes were inspected statically against the existing repository. **The full application test suite, concurrency tests, and ECS deployment were not executed by this change.** Do not interpret an open PR as a successful validation.
