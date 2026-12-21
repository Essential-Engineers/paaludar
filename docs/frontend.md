# The dashboard (frontend/)

React and TypeScript, built by Vite. FastAPI serves it at `/dashboard/` from the same address as the
API, so the sign-in cookie and the `X-CSRF-Token` header need no extra setup. `/dashboard` redirects
there. The JSON views it reads (`/dashboard/federation`, `/dashboard/leader`) are separate routes.

## Working on it

```
cd frontend
npm ci
npm run build      # writes src/paaludar/web/app/, which FastAPI serves at /dashboard/
npm run check      # lint, type-check, build, then scripts/check-dist.mjs
npm run dev        # Vite dev server; proxies the API to a demo server on 127.0.0.1:8103
```

The build output is not committed. The Docker image builds it in its own stage. Python tests use a
small fake build (`tests/test_app_page.py`), so they do not need Node.

## Browser tests

With Docker running and Node 22 and uv available, run these commands from `frontend/`.

```sh
npm ci
npx playwright install --only-shell chromium
npm run test:e2e
```

On a fresh Linux machine, add `--with-deps` to the install command. Each run builds the dashboard,
starts a fresh PostgreSQL 17 container and seeds it with simulated members and one active order.
Playwright starts FastAPI on `127.0.0.1:18766` with demo mode off. The server script overrides
`DATABASE_URL` before seeding and removes the container on exit. No provider keys are needed.

To run just the buyer workflow, use `npm run test:e2e -- --grep "buyer access"`.
Failed tests keep a trace under `frontend/test-results/`. Open it with
`npx playwright show-trace <path-to-trace.zip>`.

## Rules

- **Daybook style.** White ground, ink `#17171c`, one rani pink `#c2185b` for what is waiting on you,
  turmeric `#fff4d1` for smaller jobs. Atkinson Hyperlegible Next, with Noto Sans Kannada and
  Devanagari. Text and buttons meet 4.5:1 contrast; buttons are at least 44 px tall.
- **The order picker is in the page**, above the day, not in the top bar.
- **Demo code stays in `src/demo/`.** It registers itself on `window.paaludarExtras` and the app
  works the same without it. The build puts it in `assets/demo-*.js`; the server sends that file
  only with `PAALUDAR_DEMO=1`. `check-dist.mjs` fails if any other built file says "demo".
- **Size budget.** The page's own scripts and styles stay under 150 KB gzipped, for leaders on
  low-end phones.
- **Types** in `src/types.ts` are written by hand: the view endpoints return plain dicts, so the
  OpenAPI schema has nothing to generate them from. Keep them in step with `dashboard.py`.

## Where things are

- `App.tsx`: session, navigation by role, loading the order lists and the day's view.
- `federation.tsx`: the office bearer's order home, its jobs, the group panel and the order tools.
- `leader.tsx`: the leader's home, the member panel and changing numbers.
- `neworder.tsx`: reading a purchase order (text, voice, photo) into a draft, and checking it.
- `people.tsx`: groups and members, accounts, the record check, choosing a password.
- `ui.tsx`: dialogs, the side panel, messages. Dialogs render outside the app context, so what a
  dialog's fields need is passed in, not read with `useApp()`.
- `tasks.ts`: what is waiting on whom, as sentences, from the view payloads.
- `demo/main.tsx`: the demo bar, one-click accounts and the call player.

"What happened today" on both homes reads `/dashboard/federation/today` (the whole order) or
`/dashboard/leader/today` (one group). `src/paaludar/timeline.py` writes each line from the event log.
