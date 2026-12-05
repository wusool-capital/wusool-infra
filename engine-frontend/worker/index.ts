// Serves the app and proxies /api/v1/* to the Toolkit, so the browser stays same-origin: no CORS.

// With Google sign-in on, visitors without a valid session cookie get the sign-in page and nothing else.
// With it off, Cloudflare Access is the only gate: it signs each request and the Toolkit checks that token itself.

import { SESSION_COOKIE, SIGN_IN_COOKIE, cookieValue, hasSession } from "./session.ts";
import { SIGNED_OUT_PATH, SIGNED_OUT_REASONS, SIGN_IN_FILES, SIGN_IN_PATH, safeNext, signInPage } from "./sign-in-page.ts";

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
    if (env.GOOGLE_SIGN_IN === "true") {
      // The sign-in page's own files, public by exact path; every other file stays behind the session.
      if (SIGN_IN_FILES.has(url.pathname)) return env.ASSETS.fetch(request);
      const next = safeNext(url.searchParams.get("next"));
      const signInHref = `${LOGIN_PATH}?${new URLSearchParams({ next })}`;
      // Open on purpose: a refused person has no session.
      if (url.pathname === SIGNED_OUT_PATH) {
        const reason = url.searchParams.get("reason") ?? "";
        return signInPage(signInHref, Object.hasOwn(SIGNED_OUT_REASONS, reason) ? reason : null);
      }
      // Without the secret every cookie looks invalid and sign-in would loop forever.
      if (!env.SESSION_SECRET) return new Response("Sign-in is not configured", { status: 503 });
      const signedIn = await hasSession(request.headers.get("cookie"), env.SESSION_SECRET);
      if (url.pathname === SIGN_IN_PATH) {
        // Resolved and checked again, so no spelling of next can leave this hostname.
        const target = new URL(next, url.origin);
        const destination = target.origin === url.origin ? target.toString() : url.origin;
        return signedIn ? Response.redirect(destination, 302) : signInPage(signInHref, null);
      }
      if (!signedIn) {
        const signIn = new URL(SIGN_IN_PATH, url.origin);
        signIn.searchParams.set("next", url.pathname + url.search);
        return Response.redirect(signIn.toString(), 302);
      }
    }
    return env.ASSETS.fetch(request);
  },
};
