# Production readiness

## Verified locally

| Check | Result |
| --- | --- |
| PostgreSQL | PostgreSQL 18. Existing migration chain validated from empty. New revision ee6bb227fa41 passed fresh upgrade, downgrade by one revision, re-upgrade and Alembic schema comparison. |
| API and database tests | 29 passed, 0 failed, 0 skipped on Python 3.14.6 and PostgreSQL 18. Includes concurrent purchases, cancellation, administrative adjustments and payments, plus idempotency replay and rollback after a constraint violation. |
| Branch coverage | 84% overall, 93% order service, 91% payment service, 78% inventory service. |
| Static checks | Ruff and mypy passed. Bandit reported zero findings. |
| Runtime dependency audit | pip-audit reported no known vulnerabilities in the resolved runtime requirements. |
| Secret history scan | Gitleaks reported no leaks. |
| Container build and scan | Local Docker Desktop failed to start. GitHub Actions is configured to build and scan the image. |
| Deployment configuration | Compose configuration, deployment shell syntax and app/migration task rendering validated locally. |
| Load testing | No performance benchmark was run. |
| Production deployment | ECS configuration and runbook prepared. No AWS or GCP deployment was executed. |

## Release gates

- **P0** Validate legacy production data and migration runtime on a restored copy. Review authorization and rollback on the deploy candidate. Real payment processing requires a verified provider integration and is out of scope for this simulated workflow.
- **P1** Obtain green container and vulnerability scan results from CI. Rehearse Jenkins/ECS rollout and rollback in a staging environment. Configure managed secrets, verified database TLS, restricted metrics, ingress rate limits, alerts and database backups.
- **P2** Benchmark peak concurrency, pool utilization and p95/p99 response latency on production-like infrastructure. Validate pagination and query plans using representative data. Define an idempotency-key retention lifecycle.

**Verdict** The hardening branch is ready for draft review. Production readiness depends on the release gates above.
