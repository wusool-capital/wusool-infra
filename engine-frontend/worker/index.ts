// Serves the app and proxies /api/v1/* to the Toolkit, so the browser stays same-origin: no CORS.

// With Google sign-in on, visitors without a valid session cookie go to Google login before any file.
// With it off, Cloudflare Access is the only gate: it signs each request and the Toolkit checks that token itself.

import { SESSION_COOKIE, SIGN_IN_COOKIE, cookieValue, hasSession } from "./session.ts";

type Env = {
  ASSETS: { fetch: (request: Request) => Promise<Response> };
  /** The Toolkit's public base URL, set in wrangler.jsonc. */
  TOOLKIT_ORIGIN: string;
  /** "true" once Google sign-in gates the app. Unset keeps Cloudflare Access as the only gate. */
  GOOGLE_SIGN_IN?: string;
  /** Same value as the Toolkit's ENGINE_SESSION_SECRET. Set with `wrangler secret put`. */
  SESSION_SECRET?: string;
};

const API_PREFIX = "/api/v1/";
const LOGIN_PATH = "/api/v1/auth/google/login";
const FORWARDED_COOKIES = [SESSION_COOKIE, SIGN_IN_COOKIE];

// Fixed text per reason, so nothing from the URL is ever echoed into the page.
const SIGNED_OUT_REASONS: Record<string, string> = {
  signed_out: "You are signed out.",
  unknown_user: "This email is not a Wusool team member. Ask an admin to add it in Attio.",
  denied: "Google sign-in was cancelled.",
  expired: "The sign-in took too long. Try again.",
  failed: "Google could not confirm this account. Use your Wusool Google account.",
};

function signedOutPage(reason: string): Response {
  const html = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Wusool Engine</title>
<body style="font:14px Inter,system-ui,sans-serif;display:grid;place-items:center;min-height:100vh;margin:0;color:#000523">
<main style="max-width:360px;padding:24px"><h1 style="font-size:22px;margin:0 0 12px">Wusool Engine</h1>
<p>${SIGNED_OUT_REASONS[reason]}</p><p><a href="/" style="color:#000523">Sign in again</a></p></main></body>`;
  return new Response(html, { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
}

function forwardedCookies(request: Request): string | null {
  const header = request.headers.get("cookie");
  const kept = FORWARDED_COOKIES.flatMap((name) => {
    const value = cookieValue(header, name);
    return value === null ? [] : [`${name}=${value}`];
  });
  return kept.length > 0 ? kept.join("; ") : null;
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname.startsWith("/api/")) {
      // Anything else under /api would fall through to index.html and answer 200 with a web page.
      if (!url.pathname.startsWith(API_PREFIX)) return Response.json({ code: "not_found" }, { status: 404 });
      const proxied = new Request(new URL(url.pathname + url.search, env.TOOLKIT_ORIGIN), request);
      // Only the Engine's own cookies reach the Toolkit; Access's cookie carries the same token as its header.
      const cookies = forwardedCookies(request);
      if (cookies === null) proxied.headers.delete("cookie");
      else proxied.headers.set("cookie", cookies);
      // The sign-in answers with redirects and cookies for the browser, so the Worker must not follow them.
      return fetch(proxied, { redirect: "manual" });
    }
    // Open on purpose: a refused person has no session, and the app files are behind it.
    const reason = url.searchParams.get("reason") ?? "";
    if (env.GOOGLE_SIGN_IN === "true" && url.pathname === "/signed-out" && reason in SIGNED_OUT_REASONS) {
      return signedOutPage(reason);
    }
    // Without the secret every cookie looks invalid and sign-in would loop forever.
    if (env.GOOGLE_SIGN_IN === "true" && !env.SESSION_SECRET) {
      return new Response("Sign-in is not configured", { status: 503 });
    }
    if (env.GOOGLE_SIGN_IN === "true" && !(await hasSession(request.headers.get("cookie"), env.SESSION_SECRET))) {
      const login = new URL(LOGIN_PATH, url.origin);
      login.searchParams.set("next", url.pathname + url.search);
      return Response.redirect(login.toString(), 302);
    }
    return env.ASSETS.fetch(request);
  },
};
