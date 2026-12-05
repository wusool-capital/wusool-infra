// Checks the Toolkit's signed session cookie (an HS256 token), so the Worker can keep signed-out visitors off the app files.
// The Toolkit still verifies the cookie and the person on every API call; this only decides who gets the files.

export const SESSION_COOKIE = "engine_session";
// Sent back to the Toolkit with the session: the sign-in flow keeps its state in this one.
export const SIGN_IN_COOKIE = "engine_signin";
// Same for connecting a person's Gmail and Calendar from Settings.
export const CONNECT_COOKIE = "engine_connect";

const encoder = new TextEncoder();

export function cookieValue(header: string | null, name: string): string | null {
  for (const part of (header ?? "").split(";")) {
    const [key, ...value] = part.trim().split("=");
    if (key === name) return value.join("=");
  }
  return null;
}

function base64UrlToBytes(text: string): Uint8Array<ArrayBuffer> {
  const padded = text.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(text.length / 4) * 4, "=");
  return Uint8Array.from(atob(padded), (char) => char.charCodeAt(0));
}

export async function hasSession(cookieHeader: string | null, secret: string | undefined): Promise<boolean> {
  const token = cookieValue(cookieHeader, SESSION_COOKIE);
  const [header, payload, signature] = (token ?? "").split(".");
  if (!secret || !header || !payload || !signature) return false;
  try {
    const key = await crypto.subtle.importKey("raw", encoder.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, [
      "verify",
    ]);
    const valid = await crypto.subtle.verify("HMAC", key, base64UrlToBytes(signature), encoder.encode(`${header}.${payload}`));
    if (!valid) return false;
    const claims: unknown = JSON.parse(new TextDecoder().decode(base64UrlToBytes(payload)));
    const exp = typeof claims === "object" && claims !== null && "exp" in claims ? claims.exp : null;
    return typeof exp === "number" && exp * 1000 > Date.now();
  } catch {
    return false;
  }
}
