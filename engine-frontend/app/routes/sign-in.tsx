import { useEffect, useRef } from "react";
import { Link, useLocation } from "react-router";

// Demo copy of the Worker's sign-in page (worker/sign-in-page.ts): with Google sign-in on, the Worker serves that one instead.
export const handle = { bare: true, phone: true };

export function links() {
  return [{ rel: "stylesheet", href: "/sign-in/sign-in.css" }];
}

export function meta() {
  return [{ title: "Sign in · Wusool Engine" }];
}

declare global {
  interface Window {
    WusoolGlobe?: { mount: (canvas: HTMLCanvasElement) => () => void };
  }
}

// A public script shared with the Worker's page; Vite will not import public files, so it loads by tag, once.
let globeScript: Promise<void> | null = null;
function loadGlobe(): Promise<void> {
  globeScript ??= new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "/sign-in/globe.js";
    script.onload = () => resolve();
    script.onerror = () => {
      // Forget the failure, so the next visit to the page tries again.
      globeScript = null;
      script.remove();
      reject(new Error("Could not load the globe"));
    };
    document.head.append(script);
  });
  return globeScript;
}

export default function SignIn() {
  const globe = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    let unmount = () => {};
    let cancelled = false;
    // The panel is decoration: if the script fails, the page still signs in.
    loadGlobe().then(
      () => {
        if (!cancelled && globe.current && window.WusoolGlobe) unmount = window.WusoolGlobe.mount(globe.current);
      },
      () => {},
    );
    return () => {
      cancelled = true;
      unmount();
    };
  }, []);
  const signedOut = useLocation().pathname === "/signed-out";

  return (
    <div className="sign-in">
      <aside className="sign-in__panel">
        <canvas className="sign-in__globe" ref={globe} aria-hidden="true" />
        <div className="sign-in__brand">
          <img className="sign-in__logo" src="/sign-in/logo.png" alt="Wusool Capital" />
          <span className="sign-in__divider" />
          <span className="sign-in__product">Engine</span>
        </div>
        <div className="sign-in__statement">
          <p className="sign-in__headline">Mandates, buyers and outreach in one place.</p>
          <p className="sign-in__tagline">Wusool Capital's operating system for M&amp;A advisors.</p>
        </div>
      </aside>
      <main className="sign-in__column">
        <div className="sign-in__body">
          <h1 className="sign-in__title">Sign in to the Engine</h1>
          <p className="sign-in__lead">Use your Wusool Google account.</p>
          {signedOut && (
            <p className="sign-in__notice" role="status">
              You are signed out.
            </p>
          )}
          {/* The demo has no session: signing in just opens the app. */}
          <Link className="sign-in__google" to="/">
            <span className="sign-in__g">
              <GoogleMark />
            </span>
            Sign in with Google
          </Link>
          <p className="sign-in__foot">For the Wusool Capital team only.</p>
        </div>
      </main>
    </div>
  );
}

function GoogleMark() {
  return (
    <svg width="16" height="16" viewBox="0 0 48 48" aria-hidden="true">
      <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
      <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
      <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
      <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
    </svg>
  );
}
