import { useRef } from "react";
import logo from "../../assets/logo-line-white.png";
import { useLottie } from "../ui/use-lottie";

// Shown from the first paint until the signed-in person loads (root HydrateFallback).
// The still logo sits exactly where the animation draws it, so the swap does not jump.
export function AppLoader() {
  const animation = useRef<HTMLDivElement>(null);
  const drawn = useLottie(animation, "/loader/engine-loader.json");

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
