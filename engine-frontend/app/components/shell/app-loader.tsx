import { useEffect, useRef, useState } from "react";
import logo from "../../assets/logo-line-white.png";

// Shown from the first paint until the signed-in person loads (root HydrateFallback).
// The still logo sits exactly where the animation draws it, so the swap does not jump.
export function AppLoader() {
  const animation = useRef<HTMLDivElement>(null);
  const [drawn, setDrawn] = useState(false);

  useEffect(() => {
    const container = animation.current;
    if (!container) return;
    let destroy = () => {};
    let cancelled = false;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    // Imported here, not at the top: the player touches the DOM on import, which breaks the build's prerender.
    void import("lottie-web/build/player/lottie_light").then(({ default: lottie }) => {
      if (cancelled) return;
      const player = lottie.loadAnimation({
        container,
        renderer: "svg",
        loop: true,
        autoplay: !still,
        path: "/loader/engine-loader.json",
      });
      player.addEventListener("DOMLoaded", () => {
        if (still) player.goToAndStop(0, true);
        setDrawn(true);
      });
      destroy = () => player.destroy();
    }, () => {
      // The player failed to load: the still logo stays, which is enough.
    });
    return () => {
      cancelled = true;
      destroy();
    };
  }, []);

  return (
    <main className="app-loader" aria-busy="true">
      <div className="app-loader__stage" data-drawn={drawn ? "yes" : "no"}>
        <img className="app-loader__still" src={logo} alt="" />
        <div className="app-loader__animation" ref={animation} />
      </div>
      <p className="visually-hidden" role="status">
        Loading the Engine
      </p>
    </main>
  );
}
