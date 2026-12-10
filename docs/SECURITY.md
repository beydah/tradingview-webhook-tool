# Security policy

Use the [repository's private vulnerability reporting form](https://github.com/beydah/tradingview-webhook-tool/security/advisories/new) for security reports. Include the affected version, impact and a sanitized reproduction. Avoid sharing credentials, customer data or reports in public issues.

## Running the service

- Use independent random values for the webhook secret and dashboard admin token.
- Expose the service through HTTPS. Keep the persistent data volume and its encryption key in separate backups.
- Grant only the exchange permissions you need. Leave withdrawals disabled and use exchange IP restrictions when available.
- Keep live order execution disabled while testing. Use the isolated exchange test environment for integration checks.
- Rotate compromised credentials immediately. Review uncertain orders on the exchange before resubmitting.

See the [deployment reference](deployment.md) for configuration details.
