# 0010: The sign-in page is served by the Worker

Date: 5 Dec 2026 · Status: accepted · Builds on: 0009, AZM-187

## Context
Google sign-in is the Engine's only gate: the Worker gives the app's files only to visitors with a valid session. A signed-out visitor went straight to Google, with no page of our own. A refused sign-in landed on a plain text page. A sign-in page built as a React route could not load for the people who need it, unless the whole app bundle were opened to everyone.

## Decision
- The Worker serves the sign-in page itself (`worker/sign-in-page.ts`). A visitor without a session gets a 302 to `/sign-in?next=…`. `/signed-out?reason=…` shows the same page with the fixed reason text.
- The page's own files are public by exact path (`SIGN_IN_FILES`: the stylesheet, `globe.js`, the Inter font and the logo). Nothing else is served without a session. A prefix rule would let the single-page fallback hand out `index.html`.
- `next` follows the Toolkit's `_safe_next` rule and never points back at a sign-in page. A visitor who is already signed in and opens `/sign-in` goes on to `next`.
- Local dev runs without the Worker, so it keeps a React copy of the page (`app/routes/sign-in.tsx`) with the same CSS and globe script. Its Google button opens Home.
- The globe is a canvas script, not a library or a Lottie: about 20 KB including the land mask, and sharp at any size. The land mask is built from Natural Earth (public domain) by `scripts/build-land-mask.mjs`.

## Consequences
- The page's markup exists twice, in the Worker and in the demo route. Change both together.
- The Toolkit's redirects are unchanged: it still sends people to `/signed-out?reason=…`.
- Files under `public/sign-in/` are public. Never put anything there that a stranger should not see.
