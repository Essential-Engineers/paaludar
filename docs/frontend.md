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

- **Peacock and zari.** A Mysuru silk's colours, set once at the top of `styles.css`: peacock green
  `#0b6562` for the product and for progress, zari gold `#eab63e` only for what is waiting on you,
  madder red `#a92c22` only for trouble. Text and buttons meet 4.5:1 contrast; buttons are at least 44 px tall.
- **Anek**, one typeface across Latin, Kannada and Devanagari (Ek Type, SIL Open Font License), served
  from `/fonts`. No page asks another site for anything. A changed font file gets a new number in its name.
- **The cloth** (`cloth.tsx`) draws an order as one length of cloth: a width for each share, woven up as
  pieces are made. It is the one bold thing on a screen; keep the rest quiet. The list under it says the same in words.
- **Languages.** Twelve: English, Hindi, Kannada, Tamil, Telugu, Malayalam, Marathi, Bengali, Gujarati, Punjabi,
  Odia and Nepali. Write screens in plain English; nothing to call. `src/lang/jsx-runtime.ts` puts each sentence in the
  reader's language on its way to the page, and the public pages do the same with `src/paaludar/web/i18n/i18n.js`.
  The words are in `src/paaludar/web/i18n/<part>.<language>.json`, English on the left, `{0}` for a part that changes.
  To correct one, edit it there. A sentence with none shows in English. `npm run check` stops if a `{0}` is lost or a
  number is added. `translate="no"` keeps an element as it is. **All of them are machine drafts except a few dozen
  common words, and need a native reader before the pilot.** The phone calls are separate (`ivr/scripts.py`): Kannada, Hindi and English.
- **Frame.** A rail on a laptop; on a phone, a bar at the bottom with four pages and the rest under Menu.
  The order picker is in the page, beside the heading.
- The public pages (`src/paaludar/web/*.html`) carry their own copy of the colours and fonts.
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
- `face.tsx`: a member's own answers on a signed-in phone, with her PIN: her pay and vote, a new account.
- `paying.tsx`: the payments the federation makes itself, and recording them.
- `layout.tsx`: the heading, steps, icons, order picker and the day's news.
- `ui.tsx`: dialogs, the side panel, messages. Dialogs render outside the app context, so what a
  dialog's fields need is passed in, not read with `useApp()`.
- `tasks.ts`: what is waiting on whom, as sentences, from the view payloads.
- `demo/main.tsx`: the demo bar, one-click accounts and the call player.

"What happened today" on both homes reads `/dashboard/federation/today` (the whole order) or
`/dashboard/leader/today` (one group). `src/paaludar/timeline.py` writes each line from the event log.
