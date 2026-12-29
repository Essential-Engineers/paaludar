# Deployment plan

## What runs

| Part | What it is | Exposed to |
|---|---|---|
| Main app (`paaludar.api.main`) | API and dashboard | Federation staff and leaders, over HTTPS |
| Public app (`paaludar.api.public`) | Only `/exotel/status` and the `/exotel/stream` websocket | Exotel, over HTTPS |
| Scheduler (`scripts/scheduler.py run`) | Places the 7 pm and 8:30 am calls and retries, every 30 seconds | Nothing (outbound only) |
| PostgreSQL 17 | All data; `events` is append-only through a trigger | The apps only |
| File storage | Photos of pieces and samples, intake files, cached prompt audio | The apps only |

Outside services: Exotel (calls), Sarvam (speech), Lyzr on OpenAI (order reading, photo check,
buyer update drafts), and a payout provider (RazorpayX or Cashfree; simulated today).

## Today

Production runs at paaludar.online on one VM; demo and staging are set up as in
[environments.md](environments.md). Development runs on one laptop: Postgres in docker compose (`127.0.0.1:5442`), the apps with uvicorn,
the public app behind a tunnel for Exotel. CI builds and tests every change and publishes a container
image ([ci-cd.md](ci-cd.md)); the nightly backup and the watch are set up as described [below](#backups-and-restore).

## Pilot setup

One region in India for everything, so personal data stays in the country.

- **One small VM** (2 vCPU, 4 GB) running the main app, the public app and the scheduler as three
  services that restart on failure. The scheduler must run as exactly one copy, or calls are placed twice.
- **Managed PostgreSQL** with daily backups and point-in-time recovery, reachable only from the VM.
- **Object storage** for photos and intake files, private, with server-side encryption. Today they sit
  on local disk (`UPLOAD_DIR`), so this needs a small change in the code.
- **A reverse proxy** (Caddy or nginx) with TLS certificates. It routes the dashboard domain to the main
  app and a separate domain to the public app, so Exotel can never reach the dashboard.
- **Secrets** (Exotel, Sarvam, Lyzr, payout keys, database password) in the host's secret store or an
  environment file readable only by the service user, never in the repo. Rotate any key that has ever
  been pasted into a chat or a document.

Expected cost at pilot scale: about USD 25 to 35 a month for hosting (see the business model research).

### Production settings

```
PAALUDAR_ENV=production  # the image's default; the app refuses to start if a setting below is wrong
PAALUDAR_DEMO=0      # no demo strip, no one-click sign-in, no on-screen call player
COOKIE_SECURE=1      # session cookie only over HTTPS
PAYMENTS=            # leave empty: the federation pays by hand and records each payment; "simulated" refuses to start
ACCOUNT_KEY=         # encrypts bank accounts and UPI IDs; see below
API_DOCS=0           # hides /docs and /openapi.json
EXOTEL_STREAM_TOKEN= # set, so only Exotel can open the call stream
```

**The account key.** Add it once, before the first release that needs it, without printing it:
`echo "ACCOUNT_KEY=$(openssl rand -base64 32 | tr '+/' '-_')" >> <settings file>`. Keep one copy in a password
manager, never beside a database backup: a backup without the key shows no account, and a lost key means every
member gives her account again. To change it, set `ACCOUNT_KEY=<new>,<old>`, restart, run
`python -m paaludar.vault` in the app container, then remove the old one and restart. The release before
encryption can't read encrypted accounts: run `alembic downgrade 12db8a8ba21c` from the new image before going back.

Then create the first admin with `scripts/create_admin.py` (on a server without a terminal, send it a
hash instead of a password: [environments.md](environments.md#the-first-admin)); the admin creates office bearer and leader
accounts from the Accounts screen.

## Releasing a change

1. CI passes on `main` (tests, lint, audit, image smoke test).
2. Back up the database.
3. Deploy the new image, run `alembic upgrade head`, restart the three services.
   `deploy/deploy.sh` does steps 2 and 3 and the health checks ([ci-cd.md](ci-cd.md)).
4. Check `/healthz`, sign in, and run `GET /ledger/verify` to confirm the event chain is intact.
5. To roll back, deploy the previous version. Restore the backup only if a migration changed data.

Release outside 6:30 to 9:30 pm and the 8:30 am round, when calls are being placed.

## Monitoring

| Watch | Alert when |
|---|---|
| `/healthz` on both apps | Down for 2 minutes |
| Scheduler | No pass in 5 minutes during the call windows |
| Evening round | Fewer than 70% of members reached on an evening |
| Payouts | Any payment failed and not retried within a day |
| Ledger | `GET /ledger/verify` fails (run nightly) |
| Disk, database size, errors in logs | Above set limits |

PINs are never logged, and account numbers are masked in events, responses and stored calls; check
that server logs keep to the same rule. Keep logs 1 year, the DPDP Rules' minimum.

## Backups and restore

`deploy/nightly.sh` runs at 2:30 am. It backs up the database, restores the backup into a scratch database and
compares every table, packs the uploaded photos, and copies both to a private store away from the server. Then
`/healthz` says how old the last copy is (`backup_hours`). `.github/workflows/watch.yml` looks at the site every ten
minutes from outside; if the site is down, no copy has left for 30 hours, or the certificate is about to end, it opens
an issue, which GitHub emails to everyone watching the repository. GitHub stops the watch after 60 days without
activity in the repository: run it once by hand from the Actions tab to start it again.

**Set up once.** The store costs money (little: a few megabytes a night), so the owner decides. In Azure Cloud Shell,
with the server's own resource group and name, and a new store name of 3 to 24 small letters and digits:

```
G=<resource group> VM=<server> A=<new store name>
az storage account create -n $A -g $G -l centralindia --kind StorageV2 --sku Standard_LRS \
  --min-tls-version TLS1_2 --allow-blob-public-access false --allow-shared-key-access false
az storage container-rm create --storage-account $A -g $G --name backups
az storage account blob-service-properties update --account-name $A -g $G \
  --enable-delete-retention true --delete-retention-days 14
echo '{"rules":[{"name":"old","enabled":true,"type":"Lifecycle","definition":{"filters":{"blobTypes":["blockBlob"]},
  "actions":{"baseBlob":{"delete":{"daysAfterModificationGreaterThan":30}}}}}]}' > old.json
az storage account management-policy create --account-name $A -g $G --policy @old.json
az vm identity assign -g $G -n $VM
az role assignment create --role "Storage Blob Data Contributor" --assignee-principal-type ServicePrincipal \
  --assignee-object-id $(az vm show -g $G -n $VM --query identity.principalId -o tsv) \
  --scope $(az storage account show -n $A -g $G --query id -o tsv)/blobServices/default/containers/backups
```

Then on the server: `deploy/nightly.sh install <postgres container> <database> <superuser> <app container>
https://<store name>.blob.core.windows.net/backups`, and once by hand `/opt/paaludar-nightly/nightly.sh run`, which must
end with "done". Deleted copies can be brought back for 14 days.

**To restore**, download the newest `.dump` and `-files.tar.gz`, load the dump into an empty database with
`pg_restore --no-owner`, start the app on it with the same `ACCOUNT_KEY`, and check `GET /ledger/verify`. Do this once a
month into a scratch database. A member who asked to have her details removed is still in backups made before that, for
up to 30 days and 14 more: after restoring an old one, remove her again.

## Before the first real member list

- [ ] Hosting in India set up as above, with the production settings
- [ ] Dockerfile and CI (tests on every push) added
- [ ] Photos moved to private object storage
- [x] Bank account and UPI fields encrypted in the database ([security](security.md))
- [ ] Exotel status callback checked ([security](security.md))
- [ ] Real dialling for every member: today the scheduler only dials one allowlisted test phone
      (`EXOTEL_ALLOWED_NUMBERS`); pilot dialling needs the allowlist to become "members who agreed"
- [ ] Consent call live and every member's agreement recorded ([compliance](compliance.md))
- [x] No pretend payments: outside the demo the federation pays from its own bank or UPI app and records each
      payment with its reference, or cash with the member's PIN (a payout provider can come later)
- [x] Members can hear their pay and vote without a call, on a signed-in phone with their own PIN
- [ ] Nightly backup and watch set up on the server, and one restore done from the off-server copy
- [ ] Incident contacts written down ([security](security.md))

## Growing

At 100 federations the same design holds: one larger VM or two behind the proxy (the scheduler still
one copy), and a larger database. The limit is calls, not servers: one call per member with work each
evening, in a 2.5-hour window. Exotel's concurrent call limit for our plan must be confirmed before
growing past a few federations.
