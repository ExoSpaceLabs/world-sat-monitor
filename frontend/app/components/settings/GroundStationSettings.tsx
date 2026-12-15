"use client";
import {CatalogueSettings} from "./CatalogueSettings";
import {selectShownStations,type GroundStation} from "../../domain/ground-station";
import {MAX_RENDERED_CONES,selectConeStations,sectorExtent} from "../../domain/ground-station-cone";

type Props={stations:GroundStation[];visible:boolean;hiddenMarkerIds:number[];onHiddenMarkerIds:(v:number[])=>void;names:boolean;cones:boolean;nadir:boolean;contacts:boolean;contactMessage:string;onContacts:(v:boolean)=>void;hiddenIds:number[];opacity:number;displayKm:number;onDisplayKm:(v:number)=>void;loaded:boolean;loadError:string|null;onRefresh:()=>void;onVisibility:(v:boolean)=>void;onNames:(v:boolean)=>void;onCones:(v:boolean)=>void;onHiddenIds:(v:number[])=>void;onOpacity:(v:number)=>void;onReset:()=>void};
export function GroundStationSettings({stations,visible,hiddenMarkerIds,onHiddenMarkerIds,names,cones,nadir,contacts,contactMessage,onContacts,hiddenIds,opacity,displayKm,onDisplayKm,loaded,loadError,onRefresh,onVisibility,onNames,onCones,onHiddenIds,onOpacity,onReset}:Props){
  const shown=selectShownStations(stations,visible,hiddenMarkerIds);
  const coneSelection=selectConeStations(shown,hiddenIds);
  return <div className="settings-tab-content" role="region" aria-label="Ground station settings">
    <section><h3>VISUALIZATION</h3>
      <label className="gs-toggle"><input type="checkbox" checked={visible} onChange={e=>onVisibility(e.target.checked)}/> Station markers</label>
      <label className="gs-toggle"><input type="checkbox" checked={names} onChange={e=>onNames(e.target.checked)}/> Station names</label>
      <p className="gs-note">Only enabled, shown stations can display names, visibility cones or contact lines. Cones and contact lines are independent; hiding a station suspends both without clearing your preferences.</p>
      <label className="gs-toggle"><input type="checkbox" checked={cones} onChange={e=>onCones(e.target.checked)}/> Visibility cones</label>
      <label className="gs-toggle"><input type="checkbox" checked={contacts} onChange={e=>onContacts(e.target.checked)}/> Contact lines</label>
      {nadir&&<p className="gs-note">Nadir view: 3D visibility volumes are suspended; saved preferences are retained. Contact lines follow Earth’s surface to the satellite subpoint, not the physical slant path.</p>}
      {contacts&&<p className="gs-note" role="status" aria-label="Contact visibility status">{contactMessage}</p>}
      <label className="gs-cone-range">Volume opacity <output>{Math.round(opacity*100)}%</output><input aria-label="Volume opacity" type="range" min={0} max={1} step={0.05} value={opacity} onChange={e=>onOpacity(Number(e.target.value))}/></label>
      <label className="gs-cone-range">Visibility rendering distance <output>{displayKm.toLocaleString()} km</output><input aria-label="Visibility rendering distance" type="range" min={500} max={10000} step={500} value={displayKm} onChange={e=>onDisplayKm(Number(e.target.value))}/></label>
      <p className="gs-note">Display clipped at {displayKm.toLocaleString()} km. Unlimited or longer-range stations fade without an end cap. This does not limit contact calculations.</p>
      <h3>INDIVIDUAL STATION DISPLAY</h3>
      {loadError&&<p role="alert">{loadError} <button type="button" onClick={onRefresh}>RETRY</button></p>}
      {!loaded&&!loadError&&<p className="gs-note">Loading stations…</p>}
      {loaded&&!stations.length&&<p className="gs-note">No stations configured. Add stations in Manager.</p>}
      <div className="gs-cone-choices">{stations.map(s=><div key={s.id} className="gs-display-choice"><strong>{s.name}{s.enabled?"":" (disabled)"}{sectorExtent(s,displayKm).closed?"":" · open"}</strong><label className="gs-toggle"><input type="checkbox" aria-label={`Show station ${s.name}`} checked={!hiddenMarkerIds.includes(s.id)} onChange={e=>onHiddenMarkerIds(e.target.checked?hiddenMarkerIds.filter(id=>id!==s.id):[...hiddenMarkerIds,s.id])}/> Show station</label><label className="gs-toggle"><input type="checkbox" aria-label={`Show volume for ${s.name}`} checked={!hiddenIds.includes(s.id)} onChange={e=>onHiddenIds(e.target.checked?hiddenIds.filter(id=>id!==s.id):[...hiddenIds,s.id])}/> Show volume</label></div>)}</div>
      <p className="gs-note">{visible&&cones&&!nadir?`${coneSelection.stations.length}/${coneSelection.total} cones · maximum ${MAX_RENDERED_CONES}. `:""}Elevation mask geometry, not an RF antenna beam. Range is configured per station, not verified RF capability. Contact lines show geometric eligibility, not verified communication.</p>
    </section>
    <CatalogueSettings/>
    <button className="settings-reset" onClick={onReset}>RESET GROUND STATION SETTINGS</button>
  </div>;
}
