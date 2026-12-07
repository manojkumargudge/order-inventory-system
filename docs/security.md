# Security controls

- The service signs JWTs with HS256 and requires expiration, subject and role. It reads roles and account status from PostgreSQL on each authenticated request. Tokens expire after 30 minutes by default. Rotating the signing key invalidates existing tokens.
- Public registration creates customer accounts. Argon2id hashes passwords. Password work runs in a bounded worker pool so hashing does not block the event loop or consume unbounded memory.
- Customer records and customer order/payment reads are owner-scoped. Administrative authorization gates writes to products, inventory, fulfillment, roles and all simulated payment status endpoints.
- Authentication routes enforce per-IP and aggregate per-process limits. Apply shared limits at ingress for multi-replica deployments. Configure trusted proxy IPs or CIDRs with Uvicorn FORWARDED_ALLOW_IPS and restrict direct access to tasks. The default limiter uses the ASGI client IP.
- Production rejects debug mode and short signing keys. CORS defaults to disabled and supports explicit HTTPS origins in production. API responses include security headers and disable caching.
- The API accepts request bodies up to 64 KiB by default and reads them within ten seconds. Validation responses omit submitted values. SQL parameters are hidden in driver errors. Access logs omit raw URLs and request bodies. Use a randomly generated correlation ID and keep sensitive values out of headers used for correlation.
- Keep /metrics on a private listener or block it at public ingress. Store secrets in AWS Secrets Manager. Use a separate migration database credential with schema privileges and a runtime credential scoped to application DML.
- Use provider-signed webhooks with replay protection and server-side verification before any integration handles real payments. The current endpoints change simulated state in PostgreSQL and carry no provider settlement information.
