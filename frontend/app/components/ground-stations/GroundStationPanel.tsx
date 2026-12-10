"use client";
import {useEffect,useState,type FormEvent} from "react";
import type {GroundStation,GroundStationInput} from "../../domain/ground-station";
import {deleteGroundStation,saveGroundStation} from "../../services/ground-stations-api";
import {MAX_RENDERED_CONES,selectConeStations} from "../../domain/ground-station-cone";

type Draft={name:string;latitude_deg:string;longitude_deg:string;altitude_m:string;min_elevation_deg:string;max_range_km:string;enabled:boolean};
const emptyDraft=():Draft=>({name:"",latitude_deg:"",longitude_deg:"",altitude_m:"0",min_elevation_deg:"10",max_range_km:"1000",enabled:true});
const fields=[["latitude_deg","Latitude (°)",-90,90],["longitude_deg","Longitude (°)",-180,180],["altitude_m","Ellipsoid height (m)",-1000,100000]] as const;
type Props={stations:GroundStation[];visible:boolean;names:boolean;cones:boolean;hiddenIds:number[];opacity:number;onCones:(v:boolean)=>void;onHiddenIds:(v:number[])=>void;onOpacity:(v:number)=>void;onElevationPreview:(value:{id:number;elevation:number;range:number}|null)=>void;loaded:boolean;loadError:string|null;onVisibility:(value:boolean)=>void;onNames:(value:boolean)=>void;onSaved:(station:GroundStation)=>void;onDeleted:(id:number)=>void;onRefresh:()=>void;onClose:()=>void};
export function GroundStationPanel({stations,visible,names,cones,hiddenIds,opacity,onCones,onHiddenIds,onOpacity,onElevationPreview,loaded,loadError,onVisibility,onNames,onSaved,onDeleted,onRefresh,onClose}:Props){
  const [draft,setDraft]=useState<Draft>(emptyDraft);
  const [editing,setEditing]=useState<number|undefined>(undefined);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [confirmDelete,setConfirmDelete]=useState<number|null>(null);
  useEffect(()=>()=>onElevationPreview(null),[onElevationPreview]);
  const reset=()=>{onElevationPreview(null);setDraft(emptyDraft());setEditing(undefined);setError("");setConfirmDelete(null);};
  const edit=(s:GroundStation)=>{onElevationPreview(null);setEditing(s.id);setDraft({name:s.name,latitude_deg:String(s.latitude_deg),longitude_deg:String(s.longitude_deg),altitude_m:String(s.altitude_m),min_elevation_deg:String(s.min_elevation_deg),max_range_km:String(s.max_range_km),enabled:s.enabled});setError("");setConfirmDelete(null);};
  const submit=async(e:FormEvent<HTMLFormElement>)=>{
    e.preventDefault();setBusy(true);setError("");
    try{
      const data:GroundStationInput={name:draft.name.trim(),latitude_deg:Number(draft.latitude_deg),longitude_deg:Number(draft.longitude_deg),altitude_m:Number(draft.altitude_m),min_elevation_deg:Number(draft.min_elevation_deg),max_range_km:Number(draft.max_range_km),enabled:draft.enabled};
      onSaved(await saveGroundStation(data,editing));reset();
    }catch(e){setError(e instanceof Error?e.message:String(e));}finally{setBusy(false);}
  };
  const toggleStation=async(station:GroundStation)=>{
    setBusy(true);setError("");
    try{
      const data:GroundStationInput={name:station.name,latitude_deg:station.latitude_deg,longitude_deg:station.longitude_deg,altitude_m:station.altitude_m,min_elevation_deg:station.min_elevation_deg,max_range_km:station.max_range_km,enabled:!station.enabled};
      const saved=await saveGroundStation(data,station.id);
      onSaved(saved);
      // Do not let an already-open edit draft undo an operational toggle.
      if(editing===station.id)setDraft(current=>({...current,enabled:saved.enabled}));
    }catch(e){setError(e instanceof Error?e.message:String(e));}finally{setBusy(false);}
  };
  const remove=async(id:number)=>{
    setBusy(true);setError("");
    try{await deleteGroundStation(id);onDeleted(id);if(editing===id)reset();setConfirmDelete(null);}
    catch(e){setError(e instanceof Error?e.message:String(e));}finally{setBusy(false);}
  };
  const changeElevation=(value:string)=>{setDraft(current=>({...current,min_elevation_deg:value}));if(editing!==undefined)onElevationPreview({id:editing,elevation:Number(value),range:Number(draft.max_range_km)});};
  const changeRange=(value:string)=>{setDraft(current=>({...current,max_range_km:value}));if(editing!==undefined)onElevationPreview({id:editing,elevation:Number(draft.min_elevation_deg),range:Number(value)});};
  const coneSelection=selectConeStations(stations,hiddenIds);
  return <aside className="settings-panel ground-station-panel" aria-label="Ground stations">
    <div className="settings-head"><div><small>GROUND SEGMENT</small><h2>GROUND STATIONS</h2></div><button aria-label="Close ground stations" onClick={onClose}>×</button></div>
    <section><h3>VISUALIZATION</h3>
      <label className="gs-toggle"><input type="checkbox" checked={visible} onChange={e=>onVisibility(e.target.checked)}/> Station markers</label>
      <label className="gs-toggle"><input type="checkbox" checked={names} onChange={e=>onNames(e.target.checked)}/> Station names</label>
      <label className="gs-toggle"><input type="checkbox" checked={cones} onChange={e=>onCones(e.target.checked)}/> Visibility cones</label>
      <label className="gs-cone-range">Volume opacity <output>{Math.round(opacity*100)}%</output><input aria-label="Volume opacity" type="range" min={0} max={1} step={0.05} value={opacity} onChange={e=>onOpacity(Number(e.target.value))}/></label>
      <div className="gs-cone-choices">{stations.map(s=><label key={s.id} className="gs-toggle"><input type="checkbox" aria-label={`Show volume for ${s.name}`} checked={!hiddenIds.includes(s.id)} onChange={e=>onHiddenIds(e.target.checked?hiddenIds.filter(id=>id!==s.id):[...hiddenIds,s.id])}/>{s.name}{s.enabled?"":" (disabled)"}</label>)}</div>
      <p className="gs-note">{cones?`${coneSelection.stations.length}/${coneSelection.total} cones · maximum ${MAX_RENDERED_CONES}. `:""}Elevation mask geometry, not an RF antenna beam. Range is configured per station, not verified RF capability. Contact lines are planned separately.</p>
    </section>
    <section><h3>STATION MANAGEMENT · {stations.length}</h3>
      {loadError&&<div role="alert">{loadError} <button type="button" onClick={onRefresh}>RETRY</button></div>}
      {!loaded&&!loadError&&<p>Loading stations…</p>}
      {loaded&&!stations.length&&<p className="gs-note">No stations configured.</p>}
      {error&&<p role="alert">{error}</p>}
      {stations.map(s=><div className="gs-entry" key={s.id}><div><strong>{s.name}</strong><small>{s.latitude_deg.toFixed(3)}°, {s.longitude_deg.toFixed(3)}° · {s.enabled?"ENABLED":"DISABLED"}</small><small>MIN ELEVATION {s.min_elevation_deg}° · RANGE {s.max_range_km} km</small></div>
        <button type="button" className={`gs-activation ${s.enabled?"is-enabled":""}`} disabled={busy} onClick={()=>void toggleStation(s)} aria-label={`${s.enabled?"Disable":"Enable"} ${s.name}`}>{s.enabled?"DISABLE":"ENABLE"}</button>
        <button type="button" disabled={busy} onClick={()=>edit(s)} aria-label={`Edit ${s.name}`}>EDIT</button>
        {confirmDelete===s.id?<><button type="button" disabled={busy} onClick={()=>void remove(s.id)} aria-label={`Confirm delete ${s.name}`}>CONFIRM</button><button type="button" onClick={()=>setConfirmDelete(null)}>CANCEL</button></>:<button type="button" disabled={busy} onClick={()=>setConfirmDelete(s.id)} aria-label={`Delete ${s.name}`}>DELETE</button>}
      </div>)}
    </section>
    <section><h3>{editing===undefined?"ADD STATION":"EDIT STATION"}</h3>
      <form className="gs-form" onSubmit={submit}>
        <label>Station name<input required maxLength={128} value={draft.name} onChange={e=>setDraft({...draft,name:e.target.value})}/></label>
        {fields.map(([key,label,min,max])=><label key={key}>{label}<input type="number" step="any" required min={min} max={max} value={draft[key]} onChange={e=>setDraft({...draft,[key]:e.target.value})}/></label>)}
        <label className="gs-cone-range gs-elevation-range">Minimum elevation (°) <output>{draft.min_elevation_deg}°</output><input aria-label="Minimum elevation (°)" type="range" min={0} max={90} step={0.1} value={draft.min_elevation_deg} disabled={busy} onChange={e=>changeElevation(e.target.value)}/></label>
        <label className="gs-cone-range gs-elevation-range">Maximum slant range (km) <output>{draft.max_range_km} km</output><input aria-label="Maximum slant range (km)" type="range" min={100} max={5000} step={1} value={draft.max_range_km} disabled={busy} onChange={e=>changeRange(e.target.value)}/></label>
        {editing!==undefined&&<p className="gs-note gs-elevation-hint">Preview on the enabled cone when in scope. SAVE STATION applies the elevation mask and nominal range; CANCEL EDIT restores the stored value.</p>}
        {editing===undefined&&<label className="gs-toggle"><input type="checkbox" checked={draft.enabled} onChange={e=>setDraft({...draft,enabled:e.target.checked})}/> Enable on creation</label>}
        <button type="submit" disabled={busy||!loaded}>{editing===undefined?"ADD STATION":"SAVE STATION"}</button>
        {editing!==undefined&&<button type="button" disabled={busy} onClick={reset}>CANCEL EDIT</button>}
      </form>
    </section>
  </aside>;
}
