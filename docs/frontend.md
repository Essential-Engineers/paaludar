# The Daybook dashboard (frontend/)

React and TypeScript, built by Vite. FastAPI serves it at `/app/` from the same address as the API,
so the sign-in cookie and the `X-CSRF-Token` header work as on `/dashboard`. The old `/dashboard`
stays the default until every screen is rebuilt here.

## Working on it

```
cd frontend
npm ci
npm run build      # writes src/paaludar/web/app/, which FastAPI serves at /app/
npm run check      # lint, type-check, build, then scripts/check-dist.mjs
npm run dev        # Vite dev server; proxies the API to a demo server on 127.0.0.1:8103
```

The build output is not committed. The Docker image builds it in its own stage. Python tests use a
small fake build (`tests/test_app_page.py`), so they do not need Node.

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

## Rebuilt so far

Sign-in, the office bearer's order home and the leader's home, read only. Their buttons open the
same job on `/dashboard`. Still on `/dashboard` only: every form and action (new order, costing,
split, receipts, payments, payouts, advances, handovers, quality checks, buyer links), groups,
members, accounts, the record check, password change, and the call player. "What happened today"
needs an endpoint for the order's event log first.
