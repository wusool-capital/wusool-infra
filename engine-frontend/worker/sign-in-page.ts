// The sign-in page, served by the Worker because signed-out visitors never get the app files.
// Markup matches app/routes/sign-in.tsx (the demo's copy); both use public/sign-in/sign-in.css.

export const SIGN_IN_PATH = "/sign-in";
export const SIGNED_OUT_PATH = "/signed-out";

// The only app files a signed-out visitor may load. Exact paths: a prefix would let the SPA fallback hand out index.html.
export const SIGN_IN_FILES = new Set([
  "/sign-in/sign-in.css",
  "/sign-in/globe.js",
  "/sign-in/inter.woff2",
  "/sign-in/logo.png",
]);

// Fixed text per reason, so nothing from the URL is ever echoed into the page.
export const SIGNED_OUT_REASONS: Record<string, string> = {
  signed_out: "You are signed out.",
  unknown_user: "This email is not a Wusool team member. Ask an admin to add it in Attio.",
  denied: "Google sign-in was cancelled.",
  expired: "The sign-in took too long. Try again.",
  failed: "Google could not confirm this account. Use your Wusool Google account.",
};

// Same rule as the Toolkit's _safe_next, plus the sign-in pages themselves so a sign-in never lands back on one.
// Control characters are refused too: browsers drop tabs and newlines, so "/\t/evil.com" would become "//evil.com".
export function safeNext(path: string | null): string {
  if (
    path &&
    path.startsWith("/") &&
    !/[\u0000-\u001f\u007f]/.test(path) &&
    !path.includes("\\") &&
    !path.startsWith("//") &&
    path !== "/api" &&
    !path.startsWith("/api/") &&
    !path.startsWith(SIGN_IN_PATH) &&
    !path.startsWith(SIGNED_OUT_PATH)
  ) {
    return path;
  }
  return "/";
}

const HTML_ESCAPES: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const escapeHtml = (text: string) => text.replace(/[&<>"']/g, (char) => HTML_ESCAPES[char]);

const GOOGLE_MARK = `<svg width="16" height="16" viewBox="0 0 48 48" aria-hidden="true"><path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"/><path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z"/><path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z"/><path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"/></svg>`;

export function signInPage(signInHref: string, reason: string | null): Response {
  const notice = reason ? `<p class="sign-in__notice" role="status">${SIGNED_OUT_REASONS[reason]}</p>` : "";
  const html = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign in · Wusool Engine</title>
<link rel="icon" href="data:,">
<link rel="preload" href="/sign-in/inter.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/sign-in/sign-in.css">
</head>
<body class="sign-in">
<aside class="sign-in__panel">
<canvas class="sign-in__globe" data-globe aria-hidden="true"></canvas>
<div class="sign-in__brand"><img class="sign-in__logo" src="/sign-in/logo.png" alt="Wusool Capital"><span class="sign-in__divider"></span><span class="sign-in__product">Engine</span></div>
<div class="sign-in__statement"><p class="sign-in__headline">Mandates, buyers and outreach in one place.</p><p class="sign-in__tagline">Wusool Capital's operating system for M&amp;A advisors.</p></div>
</aside>
<main class="sign-in__column">
<div class="sign-in__body">
<h1 class="sign-in__title">Sign in to the Engine</h1>
<p class="sign-in__lead">Use your Wusool Google account.</p>
${notice}
<a class="sign-in__google" href="${escapeHtml(signInHref)}"><span class="sign-in__g">${GOOGLE_MARK}</span>Sign in with Google</a>
<p class="sign-in__foot">For the Wusool Capital team only.</p>
</div>
</main>
<script src="/sign-in/globe.js"></script>
<script>WusoolGlobe.mount(document.querySelector("[data-globe]"));</script>
</body>
</html>`;
  return new Response(html, { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
}
