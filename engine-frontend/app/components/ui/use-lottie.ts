import { type RefObject, useEffect, useState } from "react";

// Plays a Lottie file from public/ into the container. Returns true once its first frame is drawn.
// A still first frame when the person prefers reduced motion.
export function useLottie(container: RefObject<HTMLDivElement | null>, path: string): boolean {
  const [drawn, setDrawn] = useState(false);

  useEffect(() => {
    const element = container.current;
    if (!element) return;
    let destroy = () => {};
    let cancelled = false;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    // Imported here, not at the top: the player touches the DOM on import, which breaks the build's prerender.
    void import("lottie-web/build/player/lottie_light").then(({ default: lottie }) => {
      if (cancelled) return;
      const animation = lottie.loadAnimation({ container: element, renderer: "svg", loop: true, autoplay: !still, path });
      animation.addEventListener("DOMLoaded", () => {
        if (still) animation.goToAndStop(0, true);
        setDrawn(true);
      });
      destroy = () => animation.destroy();
    });
    return () => {
      cancelled = true;
      destroy();
    };
  }, [container, path]);

  return drawn;
}
