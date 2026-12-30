# Changelog

All notable changes to OpenGEO are documented here.

## Unreleased

### Security

- Removed the fixed first-login password and public recovery-code leak.
- First administrator is created from the UI, or from operator-supplied bootstrap environment variables.
- Recovery codes are stored as bcrypt hashes and returned only once to an authenticated or just-created admin.
- Added login, setup, and recovery rate limits.
- Require `AEO_SECRETS_KEY` in Docker Compose and encrypt provider secrets at rest.
- Block server-side fetches to private and loopback addresses.
- First-admin setup requires a one-time install token and a transactional lock.
- Default Compose binds ports to localhost and requires authentication.
- Rotating the API key invalidates the previous key immediately.
- Rate limits ignore forwarded client headers unless the peer is a trusted proxy.
- Recovery codes are high-entropy and single-use.
- Demo mode runs the main pipeline through the mock provider.
- Server-side HTTP fetches pin the connection to a validated public IP to close DNS rebinding.
- Cross-origin redirects drop credential headers and the request body.
- Demo mode stores synthetic measurements in an isolated database.

### Independence

- Independent OpenGEO identity, logo, palette, and typography.
- Demo data uses fictional brands and `.example` competitor domains.

### Product

- Added a provider registry with DataForSEO and a mock provider.
- Added demo mode with synthetic prompts and no paid calls.
- Documented observed vs estimated metrics.
- Schema seeding no longer recreates the placeholder brand after onboarding renames `brand_id`.

### Operations

- Unified CI on Python 3.12 and Node 22.
- Added secret scanning, dependency audit, TypeScript checks, and Compose validation.
- Added a PostgreSQL 16 CI job and API-level end-to-end coverage for setup, demo runs, and dashboard reads.
- Docker startup waits for the isolated demo database when `AEO_DEMO_MODE=true`.

## 1.0.0

- First OpenGEO release as a configurable GEO/AEO monitor.
