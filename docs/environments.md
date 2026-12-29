# Production, demo and staging

| Environment | Host | Runs | Port on the server | Who gets in |
|---|---|---|---|---|
| Production | paaludar.online | approved release of `main` | 8000 | Public landing page; accounts for the rest |
| Demo | demo.paaludar.online | the same image as production | 8100 | Proxy password, then one-click sample accounts |
| Staging | staging.paaludar.online | `staging` | 8200 | Proxy password, then normal sign-in |

Demo and staging are separate Compose projects (`paaludar-demo`, `paaludar-staging`) with their own small
Postgres, networks, volumes and passwords. Production's database, network and files are not used or changed.
Neither can reach the internet, and neither runs the scheduler or the Exotel app.

**The demo is one shared, simulated database.** Visitors see and change each other's work, so it stays behind
the proxy password, for supervised pitches only, until visitors have workspaces of their own. On demo, calls
play on screen, payments go to the simulated payer, a pasted order is read by simple rules
(`demo_reader.py`), and voice notes and photos of orders are refused.

## Files

| File | What it does |
|---|---|
| `deploy/environment.sh` | Release, reset (demo only) or show the status of demo or staging |
| `deploy/environment.compose.yml`, `deploy/environment-db.sh` | What it runs, and the database's first start |
| `deploy/caddy/environments.caddy` | The two hosts, behind passwords |
| `deploy/inventory.sh` | Read-only look at the server; prints names of settings, never values |
| `deploy/backup-check.sh` | Backs up a database and proves the backup restores |
| `deploy/nightly.sh` | Production only: a proven backup every night, copied off the server ([deployment](deployment.md#backups-and-restore)) |

## Setting it up (owner)

Run on the server as root (Azure Run Command works; nothing asks a question). Do one step at a time, and after
each check that `curl -fsS https://paaludar.online/healthz` still answers.

**1. Get the files**, apart from the production folder. `SHA` is the merged commit on `main`.

```
git clone https://github.com/Essential-Engineers/paaludar.git /opt/paaludar-environments
cd /opt/paaludar-environments && git checkout <SHA>
```

**2. Look, then back up production.** Take the container, database and role names from the inventory.

```
deploy/inventory.sh
deploy/backup-check.sh <postgres container> <database> <role> /var/backups/paaludar/production
```

Go on only if it ends with "restored and matched". Also copy the uploads volume, the env file and the Caddyfile
into the same folder, and take a copy off the server. In the inventory, production must show `PAALUDAR_DEMO=0`,
`COOKIE_SECURE=1` and `API_DOCS=0`: from this version on the app will not start otherwise.

**3. Start both.** Use the digest the "Publish" job prints for that commit. The server must be able to pull it:
make the GHCR package public, or `docker login ghcr.io` with a read-only token.

```
deploy/environment.sh demo release ghcr.io/essential-engineers/paaludar@sha256:<digest>
deploy/environment.sh staging release ghcr.io/essential-engineers/paaludar@sha256:<digest>
```

Then create the first admin on staging, as below.

**4. DNS.** In GoDaddy add two A records, `demo` and `staging`, to the server's address. Change nothing else.

**5. The proxy.** If Caddy runs in a container, its `/etc/caddy` is a mounted folder: use that one.

```
caddy hash-password                       # once per environment, with different passwords
# put "<user> <hash>" in /etc/caddy/demo.names and /etc/caddy/staging.names, readable by Caddy only
cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.before-environments
cp deploy/caddy/environments.caddy /etc/caddy/
echo 'import /etc/caddy/environments.caddy' >> /etc/caddy/Caddyfile
caddy validate --config /etc/caddy/Caddyfile && systemctl reload caddy
```

`caddy hash-password` asks for the password; run it on your own machine if the server has no terminal.
To undo, put `Caddyfile.before-environments` back and reload.

**6. Check from outside**, then rehearse. Reset the demo before each rehearsal.

```
for h in demo staging; do curl -s -o /dev/null -w "$h %{http_code}\n" https://$h.paaludar.online/dashboard/; done   # 401
cd frontend && DEMO_URL=https://demo.paaludar.online GATE_USER=<user> GATE_PASSWORD=<password> \
  npx playwright test -c playwright.demo.config.ts --project desktop       # then reset, then --project mobile
```

**7. A fresh demo every night.** "What happened today" is empty after midnight until the demo is seeded again.

```
cat > /etc/systemd/system/paaludar-demo-reset.service <<'END'
[Service]
Type=oneshot
ExecStart=/opt/paaludar-environments/deploy/environment.sh demo reset
END
cat > /etc/systemd/system/paaludar-demo-reset.timer <<'END'
[Timer]
OnCalendar=*-*-* 00:05:00 Asia/Kolkata
Persistent=true
[Install]
WantedBy=timers.target
END
systemctl daemon-reload && systemctl enable --now paaludar-demo-reset.timer
```

By hand: `deploy/environment.sh demo reset`. It signs everyone out and undoes their work, so never during a pitch.

## The first admin

Azure Run Command keeps its scripts and their output, so a password must never be in either. Type it on your
own machine and send the server only its hash. The same steps work for production, with its own app container.

1. On your own machine, in the repository, make a password of 16 or more characters in your password manager
   and run the line below. It asks for the password without showing it, and prints a hash.

   ```
   uv run python scripts/hash_password.py
   ```

2. On the server, in single quotes (the hash contains `$`):

   ```
   printf '%s' '<hash>' | docker exec -i paaludar-staging-app-1 python scripts/create_admin.py --password-hash-stdin "<name>" <phone>
   ```

3. Sign in and change the password at once, as the app asks. The hash in the log is then of no use.

With a real terminal on the server, `docker exec -it <container> python scripts/create_admin.py "<name>" <phone>`
asks for the password there instead. Neither script takes a password as an argument or prints one, and both
refuse to read one where it would show.

## Production, when a release has a migration

Production has its own compose file, so `environment.sh` doesn't touch it. Release to staging and demo first. Then, in
the production folder, one step at a time:

1. Back up with `backup-check.sh`; go on only after "restored and matched".
2. Try the migration on a copy of that backup, with the new image, before the real one.
3. Run `alembic upgrade head` once with the new image, then change the image line and restart only `app`.
4. If the checks fail, put the old image line back and restart `app`. That is safe when the migration only adds, as
   `d7b3f1a86c20` does (the release before it was run against the new schema on 2026-12-23). Leave the schema as it is.

The release with `5e0d9b7a41c6` (encrypted accounts) is different: add `ACCOUNT_KEY` to the settings file **before** step 2
([deployment](deployment.md#production-settings)), and before going back to an older image run
`alembic downgrade 12db8a8ba21c` with the new one, because the old image can't read encrypted accounts. Staging gets its
own key by itself, from the new `deploy/environment.sh`: release it from the new files, not from an older folder.

After release: create the first admin (above), who adds each real federation under **Federations**, lists it once it has
agreed in writing, and opens the form only when someone there is ready to phone buyers. No sample federations here.

## When a release goes wrong

| What failed | What `environment.sh` does |
|---|---|
| The migration | Stops. The running app is not touched |
| The new app's checks, schema unchanged | Starts the previous image again |
| The new app's checks, schema changed | Stops with the app down and the data untouched, and names the backup. Fix forward, or restore by hand |

It never restores a database by itself.

## Branches

```
feature/* or fix/* -> PR into staging -> CI -> staging -> release PR into main -> production and demo, same digest
```

Merge release PRs with a merge commit, not squash, so `staging` and `main` keep their shared history. After a
hotfix on `main`, merge `main` back into `staging`.

This change goes to `main` first, because the workflows must know about `staging` before it exists. Then, with
`gh` signed in as an owner:

```
R=repos/Essential-Engineers/paaludar
gh api $R/git/refs -f ref=refs/heads/staging -f sha=$(gh api $R/commits/main --jq .sha)

# the same rules as main, plus the browser tests, on staging and then on main
PLAYWRIGHT='(.rules[] | select(.type=="required_status_checks") | .parameters.required_status_checks)
  |= (. + [{context:"Dashboard (Playwright)",integration_id:15368}] | unique_by(.context))'
gh api $R/rulesets/30054419 | jq "$PLAYWRIGHT"' | {name:"Protect staging",target,enforcement,rules,
  conditions:{ref_name:{include:["refs/heads/staging"],exclude:[]}}}' | gh api -X POST $R/rulesets --input -
gh api $R/rulesets/30054419 | jq "$PLAYWRIGHT"' | {rules}' | gh api -X PUT $R/rulesets/30054419 --input -
```

The browser tests need to be required by name: when they fail, the image job is skipped, and GitHub counts a
skipped required check as passed.
