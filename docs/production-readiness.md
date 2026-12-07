# Production readiness

## Verified locally

| Check | Result |
| --- | --- |
| PostgreSQL | PostgreSQL 18. Existing migration chain validated from empty. New revision ee6bb227fa41 passed fresh upgrade, downgrade by one revision, re-upgrade and Alembic schema comparison. |
| API and database tests | 31 passed, 0 failed, 0 skipped locally on Python 3.14.6 and PostgreSQL 18.4. Includes concurrent purchases, cancellation, administrative adjustments and payments, plus idempotency replay and rollback after a constraint violation. |
| Branch coverage | 85% overall, 93% order service, 91% payment service, 78% inventory service. |
| Static checks | Ruff and mypy passed. Bandit reported zero findings. |
| Runtime dependency audit | pip-audit reported no known vulnerabilities in the resolved runtime requirements. |
| Secret history scan | Gitleaks reported no leaks. |
| Container build and scan | GitHub Actions built and smoke-tested the non-root Alpine 3.24 image. Trivy reported zero high or critical findings after the switch from Bookworm and removal of runtime packaging tools. The scan gate covers high and critical severities. Local Docker Desktop did not start. |
| Deployment configuration | Compose configuration, deployment shell syntax and app/migration task rendering validated locally. |
| Load testing | Two local concurrent scenarios completed and reconciled precisely to persisted stock. See the measurements below. |
| Production deployment | ECS configuration and runbook prepared. No AWS or GCP deployment was executed. |

## Synthetic migration and local load qualification

A synthetic legacy fixture loaded 80 users, 500 products, 2,000 orders, 4,000 order items, 1,200 simulated payments, and 500 inventory transactions at revision 9e88bca32c57. The upgrade to ee6bb227fa41 preserved the content of all six tables and took 4.104 seconds end to end. An attempted upgrade with a negative-stock row failed on ck_products_stock, retained the prior revision, and left the idempotency table absent. Correcting the synthetic row allowed the upgrade.

The benchmark used Python 3.14.6 and PostgreSQL 18.4 on the same Windows host. Each scenario sent in-process ASGI requests against one product at a time, with up to 16 concurrent requests. Latency was measured after admission to the concurrency slot and excludes local queue time and TCP, TLS, ingress, and container overhead. This is a contention and stock consistency check. Production capacity requires measurements on representative infrastructure.

| Scenario | Requests | Requests/sec | p50 | p95 | p99 | Peak pool checkouts | Stock reconciliation |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Orders competing for the last units | 120 | 28.4 | 373.5 ms | 1,216.9 ms | 2,127.6 ms | 10 | 60 accepted, 60 expected stock rejections, stock 60 to 0 |
| Concurrent orders and adjustments | 340 | 23.3 | 510.6 ms | 1,250.6 ms | 1,429.2 ms | 10 | 240 orders and 100 adjustments accepted, stock 200 to 60 |

Both scenarios had zero unexpected HTTP errors. To reproduce, create an empty disposable local PostgreSQL database named inventory_qualification, configure DATABASE_URL and TEST_DATABASE_URL for it, and install the development requirements. Run the following with the API settings from the README.

```sh
alembic upgrade 9e88bca32c57
psql -v ON_ERROR_STOP=1 "<local libpq connection string>" -f scripts/synthetic_legacy.sql
alembic upgrade head
python -m scripts.qualify_load
```

The loader creates synthetic rows. The benchmark adds synthetic accounts and transactions on each run.

## Release gates

- **P0** Validate legacy production data and migration runtime on a restored copy. Review authorization and rollback on the deploy candidate. Real payment processing requires a verified provider integration and is out of scope for this simulated workflow.
- **P1** Rehearse Jenkins/ECS rollout and rollback in a staging environment. Configure managed secrets, verified database TLS, restricted metrics, ingress rate limits, alerts and database backups.
- **P2** Benchmark peak concurrency, pool utilization and p95/p99 latency on production-like infrastructure. Validate large-offset pagination and query plans using representative data. Define an idempotency-key retention lifecycle.

**Verdict** The hardening branch is ready for draft review. Production readiness depends on the release gates above.
