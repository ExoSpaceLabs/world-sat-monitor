"use client";
import type {ReactNode} from "react";
export type SettingsTab="map"|"orbital"|"ground";
export function SettingsPanel({tab,onTab,onClose,children}:{tab:SettingsTab;onTab:(tab:SettingsTab)=>void;onClose:()=>void;children:ReactNode}){
  return <aside className="settings-panel unified-settings-panel" aria-label="Application settings">
    <div className="settings-head"><div><small>DISPLAY + APPLICATION CONTROL</small><h2>SETTINGS</h2></div><button onClick={onClose} aria-label="Close settings">×</button></div>
    <div className="sat-manager-tabs settings-tabs" role="tablist" aria-label="Settings category">
      {([["map","MAP"],["orbital","ORBITAL"],["ground","GROUND STATIONS"]] as const).map(([id,label])=><button type="button" key={id} role="tab" aria-selected={tab===id} className={tab===id?"active":""} onClick={()=>onTab(id)}>{label}</button>)}
    </div>
    {children}
  </aside>;
}
