# ECS deployment and rollback

The repository provides a task-definition template and a Jenkins deployment script for an existing ECS Fargate environment. Configure the Linux Docker-capable Jenkins agent with AWS CLI, Python 3 and short-lived AWS credentials. Use a dedicated deployment role with ECR push, ECS service/task-definition operations, and IAM pass-role scoped to this application. Configure the cluster, service, and ECR repository in Jenkinsfile.

## Release procedure

1. Confirm both PR checks pass and promote a reviewed commit via the normal main-branch process. Verify the container image scan. Back up PostgreSQL and rehearse the migration against a restored copy.
2. Audit legacy rows for stock below zero, quantities below one, and negative, zero-priced or nonfinite monetary values disallowed by [the new constraints](../alembic/versions/ee6bb227fa41_protect_order_and_inventory.py). The migration fails and rolls back if stored rows violate these constraints. Repair the source data with the business owner first.
3. Set up the existing ECS service with private networking, ingress TLS and an ALB target group configured for /health/ready. Enable the ECS deployment circuit breaker. Render the template using real IAM roles, account IDs and Secrets Manager ARNs. Size the task memory for the three concurrent Argon2 workers and measure load before fixing the replica count.
4. Grant the ECS execution role permission to read the app secrets and the migration secret, and the appropriate KMS key if applicable. Supply the migration database secret ARN to Jenkins. Both connection URLs must target the same PostgreSQL database and schema. Ensure that the migration role can alter the existing tables. Grant application DML and sequence usage on existing objects and configure the migration role's default privileges so the application can use newly created tables, including idempotency_keys. Require verified database TLS in production.
5. Run the main Jenkins build with DEPLOY enabled. Jenkins runs the checks, pins the ECR digest, starts a single migration task using the service's network configuration, and checks its exit code before updating the service. Alembic takes a PostgreSQL advisory transaction lock, so overlapping migration commands serialize even across different deployment runners.
6. Check the deployed revision, readiness, CloudWatch errors and stock/payment smoke tests using test accounts. The release script verifies ECS stabilized on the requested revision. Keep the prior task definition ARN for rollback.

## Rollback

- Migration failure leaves the existing service revision in place. Inspect the migration task's logs and database state. Fix the cause and retry using the same artifact when appropriate.
- For application regressions, allow the ECS circuit breaker to roll back or use the recorded prior task definition. Confirm it is compatible with the migrated schema and restrictions before restarting old code.
- The new schema is additive but older releases may offer unsafe status routes. Keep the database constraints and table in place where possible and prefer a forward fix for exposed security behavior. If a database downgrade is necessary, stop writes, preserve a snapshot and plan reconciliation first. Downgrading this revision drops all persisted idempotency keys. Replays can create duplicate orders after those keys are deleted.
- If restoration is necessary, reconcile writes since the backup before reopening traffic. Verify stock totals and order/payment states after recovery.

[AWS ECS run-task reference](https://docs.aws.amazon.com/cli/latest/reference/ecs/run-task.html)
