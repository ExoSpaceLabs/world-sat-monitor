"use client";

import {usePathname} from "next/navigation";
import {useSyncExternalStore, type ReactNode} from "react";
import {AboutControl} from "../about/AboutPanel";
import {WorldSatMonitor} from "./WorldSatMonitor";

type Workspace = "globe" | "analysis";
const WORKSPACE_CHANGE = "worldsat:workspace-change";

function subscribeWorkspace(onChange: () => void) {
  window.addEventListener("popstate", onChange);
  window.addEventListener(WORKSPACE_CHANGE, onChange);
  return () => {
    window.removeEventListener("popstate", onChange);
    window.removeEventListener(WORKSPACE_CHANGE, onChange);
  };
}

function readPathname() {
  return window.location.pathname;
}

function navigateWorkspace(workspace: Workspace) {
  const path = workspace === "analysis" ? "/analysis" : "/";
  if (readPathname() === path) return;
  // Both route pages are empty; the persistent shell owns their actual content.
  // Change URL/history in the same document without waiting for an RSC request.
  window.history.pushState(null, "", path);
  window.dispatchEvent(new Event(WORKSPACE_CHANGE));
}

// The server pathname supplies the initial route for direct entry and hydration.
// The browser history is authoritative for local workspace transitions.
export function WorkspaceShell({children}: {children: ReactNode}) {
  const serverPathname = usePathname();
  const pathname = useSyncExternalStore(subscribeWorkspace, readPathname, () => serverPathname);
  const analysis = pathname === "/analysis" || pathname === "/analysis/";
  if (!analysis && pathname !== "/") return children;
  return (
    <>
      <WorldSatMonitor workspace={analysis ? "analysis" : "globe"} onNavigate={navigateWorkspace}/>
      <AboutControl/>
    </>
  );
}
