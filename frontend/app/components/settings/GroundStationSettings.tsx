"use client";
import type {GroundStation} from "../../domain/ground-station";
import {MAX_RENDERED_CONES,selectConeStations,sectorExtent} from "../../domain/ground-station-cone";

type Props={stations:GroundStation[];visible:boolean;names:boolean;cones:boolean;hiddenIds:number[];opacity:number;displayKm:number;onDisplayKm:(v:number)=>void;loaded:boolean;loadError:string|null;onRefresh:()=>void;onVisibility:(v:boolean)=>void;onNames:(v:boolean)=>void;onCones:(v:boolean)=>void;onHiddenIds:(v:number[])=>void;onOpacity:(v:number)=>void;onReset:()=>void};
export function GroundStationSettings({stations,visible,names,cones,hiddenIds,opacity,displayKm,onDisplayKm,loaded,loadError,onRefresh,onVisibility,onNames,onCones,onHiddenIds,onOpacity,onReset}:Props){
  const coneSelection=selectConeStations(stations,hiddenIds);
  return <div className="settings-tab-content" role="region" aria-label="Ground station settings">
    <section><h3>VISUALIZATION</h3>
      <label className="gs-toggle"><input type="checkbox" checked={visible} onChange={e=>onVisibility(e.target.checked)}/> Station markers</label>
      <label className="gs-toggle"><input type="checkbox" checked={names} onChange={e=>onNames(e.target.checked)}/> Station names</label>
      <p className="gs-note">Turning off station markers also hides station names. Visibility volumes remain independently controlled and may still be visible without markers or names.</p>
      <label className="gs-toggle"><input type="checkbox" checked={cones} onChange={e=>onCones(e.target.checked)}/> Visibility cones</label>
      <label className="gs-cone-range">Volume opacity <output>{Math.round(opacity*100)}%</output><input aria-label="Volume opacity" type="range" min={0} max={1} step={0.05} value={opacity} onChange={e=>onOpacity(Number(e.target.value))}/></label>
      <label className="gs-cone-range">Visibility rendering distance <output>{displayKm.toLocaleString()} km</output><input aria-label="Visibility rendering distance" type="range" min={500} max={10000} step={500} value={displayKm} onChange={e=>onDisplayKm(Number(e.target.value))}/></label>
      <p className="gs-note">Display clipped at {displayKm.toLocaleString()} km. Unlimited or longer-range stations fade without an end cap. This does not limit contact calculations.</p>
      <h3>INDIVIDUAL VISIBILITY VOLUMES</h3>
      {loadError&&<p role="alert">{loadError} <button type="button" onClick={onRefresh}>RETRY</button></p>}
      {!loaded&&!loadError&&<p className="gs-note">Loading stations…</p>}
      {loaded&&!stations.length&&<p className="gs-note">No stations configured. Add stations in Manager.</p>}
      <div className="gs-cone-choices">{stations.map(s=><label key={s.id} className="gs-toggle"><input type="checkbox" aria-label={`Show volume for ${s.name}`} checked={!hiddenIds.includes(s.id)} onChange={e=>onHiddenIds(e.target.checked?hiddenIds.filter(id=>id!==s.id):[...hiddenIds,s.id])}/>{s.name}{s.enabled?"":" (disabled)"}{sectorExtent(s,displayKm).closed?"":" · open"}</label>)}</div>
      <p className="gs-note">{cones?`${coneSelection.stations.length}/${coneSelection.total} cones · maximum ${MAX_RENDERED_CONES}. `:""}Elevation mask geometry, not an RF antenna beam. Range is configured per station, not verified RF capability. Contact lines are planned separately.</p>
    </section>
    <button className="settings-reset" onClick={onReset}>RESET GROUND STATION SETTINGS</button>
  </div>;
}
