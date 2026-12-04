// Serves the app and proxies /api/v1/* to the Toolkit, so the browser stays same-origin: no CORS.

// With Google sign-in on, a visitor without a valid session cookie is sent to the Toolkit's Google login before any file is served.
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
