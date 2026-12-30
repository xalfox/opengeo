# Security Policy

## Supported versions

Security fixes are applied to the latest `main` branch.

## Reporting a vulnerability

Do not open a public issue for a suspected vulnerability.

Email the maintainers through the private contact on the GitHub repository, or use GitHub private vulnerability reporting if it is enabled.

Include:

- Affected version or commit
- Reproduction steps
- Impact
- Any suggested fix

You should receive an acknowledgement within 7 days.

## Operator checklist

- Set unique `POSTGRES_PASSWORD`, `AEO_API_KEY`, and `AEO_SECRETS_KEY`.
- Create the first admin from the UI with the one-time install token printed at first start.
- Store the recovery code offline. It is shown once and is not written to logs.
- Set `AUTH_COOKIE_SECURE=true` behind TLS.
- Keep `AEO_REQUIRE_USER_SESSION=true`. Anonymous access is denied unless `AEO_ENV=development` and `AEO_ALLOW_ANONYMOUS=true`.
- Bind published ports to localhost unless a reverse proxy is in front.
- Keep `.env` out of git.
- Rotate provider keys if they were ever committed or shared.
- After rotating `AEO_API_KEY`, the previous key stops working immediately.
