"use client";

import {usePathname} from "next/navigation";
import type {ReactNode} from "react";
import {AboutControl} from "../about/AboutPanel";
import {WorldSatMonitor} from "./WorldSatMonitor";

// This layout remains mounted during client navigation. Both routes reuse
// the same monitor instance, simulation clock, settings and WebGL canvas.
export function WorkspaceShell({children}: {children: ReactNode}) {
  const pathname = usePathname();
  const analysis = pathname === "/analysis" || pathname === "/analysis/";
  if (!analysis && pathname !== "/") return children;
  return (
    <>
      <WorldSatMonitor workspace={analysis ? "analysis" : "globe"}/>
      <AboutControl/>
    </>
  );
}
