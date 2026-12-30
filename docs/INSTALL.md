# Installation

## Requirements

- Docker Engine and Docker Compose
- A host that can run PostgreSQL 16
- Optional: DataForSEO API credentials for live measurements

Python 3.12 and Node 22 are required only for local development and tests.

## Fresh install

```bash
git clone https://github.com/xalfoxmiss/opengeo.git
cd opengeo
cp .env.example .env
```

Edit `.env`:

1. `POSTGRES_PASSWORD` — required
2. `AEO_API_KEY` — required
3. `AEO_SECRETS_KEY` — required to encrypt stored provider credentials
4. Leave `AEO_BOOTSTRAP_ADMIN_*` empty to create the admin in the UI
5. Copy the one-time install token from `docker compose logs app`

```bash
docker compose --profile ui up -d --build
```

Wait for health:

```bash
curl -fsS http://127.0.0.1:8100/health
```

Open http://127.0.0.1:8180, enter the install token, and create the first administrator. Save the recovery code.

Published ports bind to `127.0.0.1` by default. Anonymous API access is denied.

## Demo mode

Set `AEO_DEMO_MODE=true` before starting. Demo mode uses a separate database (`<db>_demo` on PostgreSQL, `*.demo.db` on SQLite), seeds fictional brands such as Northwind Analytics, runs the mock provider, and blocks paid DataForSEO calls.

Demo observations are labeled as demonstration data and never share a store with live measurements.

## Production

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile ui up -d --build
```

The production overlay:

- Does not publish the API port
- Sets secure cookies
- Requires a user session for browser flows
- Disables demo mode

Put TLS in front of the web container.

## Upgrade

```bash
git pull
docker compose --profile ui up -d --build
```

The API container runs migrations on start. Migrations are additive and safe to re-run.

## Backup and restore

The `backup` service runs `pg_dump` on `BACKUP_CRON`. Configure S3-compatible storage if you want off-host copies.

Manual dump:

```bash
docker compose exec postgres pg_dump -U aeo aeo > opengeo-$(date +%F).sql
```

Restore into an empty database:

```bash
cat opengeo-YYYY-MM-DD.sql | docker compose exec -T postgres psql -U aeo aeo
```

## Recovery

- Lost admin password: use the recovery code on the login page.
- Lost recovery code: an operator with database access can rotate credentials by creating a new hash, or restore from backup.
- Failed migration: restore the last dump, then start the previous image.
