# CI/CD

`.github/workflows/ci-cd.yml` runs on every pull request and on pushes to `main` and `staging`, which also
publish the image; `main` and `v*` tags deploy it once that is enabled. Demo and staging are released by
hand for now ([environments.md](environments.md)). `.github/workflows/codeql.yml` adds code scanning.

| Job | What it checks | Fails when |
|---|---|---|
| Lint, lockfile, migrations | `uv lock --check`, ruff (bug rules only: syntax, undefined names, unused imports), one Alembic head | `uv.lock` is stale, ruff finds a bug, two branches added migrations |
| Page scripts | Pulls the inline scripts out of `src/paaludar/web/*.html`; `node --check` and eslint `no-undef` (`tools/web-lint`) | A page script has a syntax error or calls something that no longer exists |
| Dashboard (Playwright) | Runs Chromium against the built dashboard, FastAPI and a disposable PostgreSQL 17 container | A browser workflow fails |
| Tests | The full pytest suite on Postgres 17, including the migration test | Any test fails |
| Migrations up, down and up again | Every migration applied to an empty database, undone to empty, applied again; `alembic check` | A migration cannot be undone, or the models and migrations differ |
| Secrets and dependency audit | gitleaks over the whole history; pip-audit on the locked, hashed runtime dependencies | A key is committed, or a dependency has a known vulnerability |
| Build and smoke-test the image | Builds `Dockerfile`, migrates an empty database from it, starts both apps, probes them, runs the scheduler, checks it is not root | The image does not start, or the public app serves more than the Exotel endpoints |
| Publish | Pushes to `ghcr.io/essential-engineers/paaludar` tagged by commit SHA, `main`, `latest` and the version on tags | Pushes and manual runs only |
| Deploy | Copies `deploy/` to the server and runs `deploy.sh` with the image digest | Only when enabled (below) |

Run the same checks locally before pushing:

```
uv lock --check && uv run --frozen ruff check . && uv run --frozen pytest -q
(cd tools/web-lint && npm ci && npm run check)
(cd frontend && npm ci && npm run check && npx playwright install --only-shell chromium && npm run test:e2e)
docker build -t paaludar:local .
```

## Releasing

A merge to `main` publishes an image; tag `vX.Y.Z` for a named release. With deployment enabled, the
deploy job waits for a reviewer, then `deploy.sh` on the server:

1. refuses to run inside the call windows (6:15 to 9:45 pm and 8:15 to 9:15 am IST) unless forced
   (the manual run's "force" box);
2. pulls the image by digest and backs up the database with `pg_dump`;
3. runs `alembic upgrade head`, then restarts the app, public and scheduler services;
4. checks `/healthz`, the public app and the scheduler. If a check fails it puts the previous image
   back. It never restores the database by itself: restore the backup by hand only if a migration
   changed data.

After a release, sign in and open **Check the record** to confirm the event chain is intact.

## Turning deployment on

On the server (docs/deployment.md, pilot setup): Docker with the compose plugin, the reverse proxy
sending the dashboard domain to `127.0.0.1:8000` and the Exotel domain to `127.0.0.1:8001`, and the
settings in `/etc/paaludar/paaludar.env` (`DATABASE_URL`, the Exotel, Sarvam and Lyzr keys,
`PUBLIC_BASE_URL`, `COOKIE_SECURE=1`, `PAALUDAR_DEMO=0`), readable only by the deploy user. The server
must be able to pull the image: make the GHCR package public, or `docker login ghcr.io` there.

In GitHub, Settings > Environments > `production`: add a required reviewer, and the secrets
`DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY` (a key used only for deploys) and `DEPLOY_KNOWN_HOSTS`
(`ssh-keyscan <host>`). Then set the repository variables `DEPLOY_ENABLED=true`, and optionally
`DEPLOY_URL` and `DEPLOY_PATH` (default `/opt/paaludar`).

The scheduler runs `scripts/scheduler.py run`, which simulates calls today. Dialling every member for
real is not built yet (`--dial` rings one allowlisted phone), so a deployed scheduler places no real calls.
