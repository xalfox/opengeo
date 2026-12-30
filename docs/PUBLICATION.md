# Publication notes

This document is for operators preparing an OpenGEO source release. It contains no secret values.

## Demo isolation

Demo mode (`AEO_DEMO_MODE=true`) writes synthetic measurements to a separate store:

- PostgreSQL: `<database>_demo` (for example `aeo_demo`)
- SQLite: `*.demo.db`

Live and demo runs also carry a `data_class` label. Startup refuses to serve a store that mixes live and demonstration rows. Docker entrypoint creates and waits for the demo database before migrations.

Demo seed data uses fictional brands such as Northwind Analytics and `.example` competitor domains.

## DNS pinning

Server-side HTTP fetches resolve the hostname, reject private answers, and pin the TCP connection to a validated public IP. Redirect hops are checked the same way. Cross-origin redirects drop Authorization and other credential headers, and they also drop the request body, so API keys and prompt payloads are not forwarded to another host. This closes DNS rebinding against citation resolution, GEO audit, alerts, and OpenRouter research calls.

## License

OpenGEO is released under the MIT License. Keep `LICENSE` with every copy or substantial portion of the software.

## Candidate tree

A source release excludes `.git` from other repositories, `.env`, `.private`, `node_modules`, `.venv`, `dist`, `data`, and local `*.db` files. Include `LICENSE` (MIT), `README.md`, and `docs/INSTALL.md`.
