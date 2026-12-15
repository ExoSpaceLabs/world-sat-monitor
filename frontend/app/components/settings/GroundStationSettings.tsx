"use client";
import {CatalogueSettings} from "./CatalogueSettings";
import {MAX_RENDERED_CONES} from "../../domain/ground-station-cone";

type Props={visible:boolean;names:boolean;cones:boolean;nadir:boolean;contacts:boolean;contactMessage:string;onContacts:(v:boolean)=>void;opacity:number;displayKm:number;onDisplayKm:(v:number)=>void;onVisibility:(v:boolean)=>void;onNames:(v:boolean)=>void;onCones:(v:boolean)=>void;onOpacity:(v:number)=>void;onReset:()=>void};
export function GroundStationSettings({visible,names,cones,nadir,contacts,contactMessage,onContacts,opacity,displayKm,onDisplayKm,onVisibility,onNames,onCones,onOpacity,onReset}:Props){
  return <div className="settings-tab-content" role="region" aria-label="Ground station settings">
    <section><h3>VISUALIZATION</h3>
      <label className="gs-toggle"><input type="checkbox" checked={visible} onChange={e=>onVisibility(e.target.checked)}/> Station markers</label>
      <label className="gs-toggle"><input type="checkbox" checked={names} onChange={e=>onNames(e.target.checked)}/> Station names</label>
      <p className="gs-note">Only enabled stations can display names, visibility cones or contact lines. Cones and contact lines are independent; disabling a station suspends both without clearing its volume preference. Manage individual volumes in Manager.</p>
      <label className="gs-toggle"><input type="checkbox" checked={cones} onChange={e=>onCones(e.target.checked)}/> Visibility cones</label>
      <label className="gs-toggle"><input type="checkbox" checked={contacts} onChange={e=>onContacts(e.target.checked)}/> Contact lines</label>
      {nadir&&<p className="gs-note">Nadir view: 3D visibility volumes are suspended; saved preferences are retained. Contact lines follow Earth’s surface to the satellite subpoint, not the physical slant path.</p>}
      {contacts&&<p className="gs-note" role="status" aria-label="Contact visibility status">{contactMessage}</p>}
      <label className="gs-cone-range">Volume opacity <output>{Math.round(opacity*100)}%</output><input aria-label="Volume opacity" type="range" min={0} max={1} step={0.05} value={opacity} onChange={e=>onOpacity(Number(e.target.value))}/></label>
      <label className="gs-cone-range">Visibility rendering distance <output>{displayKm.toLocaleString()} km</output><input aria-label="Visibility rendering distance" type="range" min={500} max={10000} step={500} value={displayKm} onChange={e=>onDisplayKm(Number(e.target.value))}/></label>
      <p className="gs-note">Display clipped at {displayKm.toLocaleString()} km. Unlimited or longer-range stations fade without an end cap. This does not limit contact calculations.</p>
      <p className="gs-note">Maximum {MAX_RENDERED_CONES} rendered volumes. Elevation mask geometry, not an RF antenna beam. Range is configured per station, not verified RF capability. Contact lines show geometric eligibility, not verified communication.</p>
    </section>
    <CatalogueSettings/>
    <button className="settings-reset" onClick={onReset}>RESET GROUND STATION SETTINGS</button>
  </div>;
}
