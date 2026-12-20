"use client";
import {useEffect,useMemo,useRef,useState,type FormEvent} from "react";
import {isProviderStation,type GroundStation,type GroundStationInput} from "../../domain/ground-station";
import {deleteGroundStation,saveGroundStation,setGroundStationEnabled,setGroundStationsEnabled} from "../../services/ground-stations-api";
import {GroundStationCatalogue} from "./GroundStationCatalogue";
import {CatalogueSourceDetails} from "./CatalogueSourceDetails";

type Draft={name:string;latitude_deg:string;longitude_deg:string;altitude_m:string;min_elevation_deg:string;max_range_km:string;unlimited:boolean;enabled:boolean};
const emptyDraft=():Draft=>({name:"",latitude_deg:"",longitude_deg:"",altitude_m:"0",min_elevation_deg:"10",max_range_km:"1000",unlimited:true,enabled:true});
const fields=[["latitude_deg","Latitude (°)",-90,90],["longitude_deg","Longitude (°)",-180,180],["altitude_m","Ellipsoid height (m)",-1000,100000]] as const;
type Props={stations:GroundStation[];hiddenVolumeIds:number[];onHiddenVolumeIds:(ids:number[])=>void;onElevationPreview:(value:{id:number;elevation:number;range:number|null}|null)=>void;loaded:boolean;loadError:string|null;onSaved:(station:GroundStation)=>void;onBulkEnabled:(ids:number[],enabled:boolean)=>void;onDeleted:(id:number)=>void;onRefresh:()=>void};
export function GroundStationPanel({stations,hiddenVolumeIds,onHiddenVolumeIds,onElevationPreview,loaded,loadError,onSaved,onBulkEnabled,onDeleted,onRefresh}:Props){
  const formRef=useRef<HTMLFormElement>(null);
  const [tab,setTab]=useState<"managed"|"catalogue">("managed");
  const [importBusy,setImportBusy]=useState(false);
  const [draft,setDraft]=useState<Draft>(emptyDraft);
  const [editing,setEditing]=useState<number|undefined>(undefined);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [confirmDelete,setConfirmDelete]=useState<number|null>(null);
  const [query,setQuery]=useState("");
  const [providerFilter,setProviderFilter]=useState("all");
  const [activationFilter,setActivationFilter]=useState("all");
  const [page,setPage]=useState(0);
  const [bulkScope,setBulkScope]=useState<"filtered"|"all">("filtered");
  const [bulkConfirmation,setBulkConfirmation]=useState<{kind:"activation"|"volume";value:boolean;ids:number[];scope:string}|null>(null);
  const [bulkNotice,setBulkNotice]=useState("");
  const [customNotice,setCustomNotice]=useState("");
  const pageSize=25;
  const stationProvider=(s:GroundStation)=>s.origin==="provider"?(s.provider??"unknown"):"custom";
  const providerOptions=useMemo(()=>Array.from(new Set(stations.map(stationProvider))).sort(),[stations]);
  const filtered=useMemo(()=>{const term=query.trim().toLowerCase();return stations.filter(s=>(providerFilter==="all"||stationProvider(s)===providerFilter)&&(activationFilter==="all"||s.enabled===(activationFilter==="enabled"))&&(!term||[s.name,String(s.id),s.provider_station_id??""].some(v=>v.toLowerCase().includes(term))));},[stations,query,providerFilter,activationFilter]);
  const pageCount=Math.max(1,Math.ceil(filtered.length/pageSize));
  const currentPage=Math.min(page,pageCount-1);
  const visibleStations=filtered.slice(currentPage*pageSize,(currentPage+1)*pageSize);
  const hiddenVolumes=new Set(hiddenVolumeIds);
  const bulkTargets=bulkScope==="all"?stations:filtered;
  const bulkDisabled=busy||!loaded||!!bulkConfirmation;
  const beginBulk=(kind:"activation"|"volume",value:boolean)=>{
    if(!bulkTargets.length||bulkDisabled)return;
    setError("");setBulkNotice("");setConfirmDelete(null);
    setBulkConfirmation({kind,value,ids:bulkTargets.map(s=>s.id),scope:bulkScope==="all"?"all registered":"matching filters"});
  };
  const applyBulk=async()=>{
    if(!bulkConfirmation||busy)return;
    const {kind,value,ids}=bulkConfirmation;
    setBusy(true);setError("");setBulkNotice("");
    try{
      if(kind==="activation"){
        const result=await setGroundStationsEnabled(ids,value);
        onBulkEnabled(result.updated_ids,value);
        if(editing!==undefined&&ids.includes(editing))setDraft(current=>({...current,enabled:value}));
        onRefresh();
        setBulkNotice(`${result.updated_ids.length} station activations changed.`);
      }else{
        const next=new Set(hiddenVolumeIds);
        for(const id of ids){if(value)next.delete(id);else next.add(id);}
        onHiddenVolumeIds(Array.from(next));
        setBulkNotice(`Volume preference applied to ${ids.length} stations.`);
      }
    }catch(e){setError(e instanceof Error?e.message:String(e));onRefresh();}
    finally{setBulkConfirmation(null);setBusy(false);}
  };
  useEffect(()=>()=>onElevationPreview(null),[onElevationPreview]);
  const reset=()=>{onElevationPreview(null);setDraft(emptyDraft());setEditing(undefined);setError("");setConfirmDelete(null);};
  const edit=(s:GroundStation)=>{if(isProviderStation(s))return;onElevationPreview(null);setEditing(s.id);setDraft({name:s.name,latitude_deg:String(s.latitude_deg),longitude_deg:String(s.longitude_deg),altitude_m:String(s.altitude_m),min_elevation_deg:String(s.min_elevation_deg),max_range_km:String(s.max_range_km??1000),unlimited:s.max_range_km===null,enabled:s.enabled});setError("");setConfirmDelete(null);requestAnimationFrame(()=>formRef.current?.scrollIntoView({block:"nearest"}));};
  const submit=async(e:FormEvent<HTMLFormElement>)=>{
    e.preventDefault();if(busy||importBusy||bulkConfirmation)return;setBusy(true);setError("");setCustomNotice("");
    try{
      const data:GroundStationInput={name:draft.name.trim(),latitude_deg:Number(draft.latitude_deg),longitude_deg:Number(draft.longitude_deg),altitude_m:Number(draft.altitude_m),min_elevation_deg:Number(draft.min_elevation_deg),max_range_km:draft.unlimited?null:Number(draft.max_range_km),enabled:draft.enabled};
      const saved=await saveGroundStation(data,editing);onSaved(saved);reset();if(editing===undefined)setCustomNotice(`${saved.name} added. Manage it in Managed.`);
    }catch(e){setError(e instanceof Error?e.message:String(e));}finally{setBusy(false);}
  };
  const toggleStation=async(station:GroundStation)=>{
    setBusy(true);setError("");
    try{
      const data:GroundStationInput={name:station.name,latitude_deg:station.latitude_deg,longitude_deg:station.longitude_deg,altitude_m:station.altitude_m,min_elevation_deg:station.min_elevation_deg,max_range_km:station.max_range_km,enabled:!station.enabled};
      const saved=isProviderStation(station)?await setGroundStationEnabled(station.id,!station.enabled):await saveGroundStation(data,station.id);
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
  const changeElevation=(value:string)=>{setDraft(current=>({...current,min_elevation_deg:value}));if(editing!==undefined&&(draft.unlimited||validRange(draft.max_range_km)))onElevationPreview({id:editing,elevation:Number(value),range:draft.unlimited?null:Number(draft.max_range_km)});};
  const validRange=(value:string)=>Number.isSafeInteger(Number(value))&&Number(value)>0;
  const changeRange=(value:string)=>{setDraft(current=>({...current,max_range_km:value}));if(editing!==undefined&&validRange(value))onElevationPreview({id:editing,elevation:Number(draft.min_elevation_deg),range:Number(value)});};
  const changeMode=(unlimited:boolean)=>{const value=validRange(draft.max_range_km)?draft.max_range_km:"1000";setDraft(current=>({...current,unlimited,max_range_km:value}));if(editing!==undefined)onElevationPreview({id:editing,elevation:Number(draft.min_elevation_deg),range:unlimited?null:Number(value)});};
  const editor=<>{editing===undefined&&customNotice&&<p role="status">{customNotice}</p>}{error&&<div className="sat-manager-error" role="alert">{error}</div>}<div className="sat-manager-divider">{editing===undefined?"MANUAL ENTRY":"EDIT STATION"}</div><section className="gs-manager-editor">
      <form className="gs-form" onSubmit={submit} ref={formRef}>
        <label>Station name<input required maxLength={128} value={draft.name} onChange={e=>setDraft({...draft,name:e.target.value})}/></label>
        {fields.map(([key,label,min,max])=><label key={key}>{label}<input type="number" step="any" required min={min} max={max} value={draft[key]} onChange={e=>setDraft({...draft,[key]:e.target.value})}/></label>)}
        <label className="gs-cone-range gs-elevation-range">Minimum elevation (°) <output>{draft.min_elevation_deg}°</output><input aria-label="Minimum elevation (°)" type="range" min={0} max={90} step={0.1} value={draft.min_elevation_deg} disabled={busy} onChange={e=>changeElevation(e.target.value)}/></label>
        <label className="gs-cone-range gs-elevation-range">Maximum nominal slant range<select aria-label="Nominal range mode" value={draft.unlimited?"unlimited":"custom"} disabled={busy} onChange={e=>changeMode(e.target.value==="unlimited")}><option value="unlimited">Unlimited (no configured limit)</option><option value="custom">Custom</option></select></label>
        {!draft.unlimited&&<><label className="gs-cone-range gs-elevation-range">Maximum slant range (km) <output>{draft.max_range_km} km</output><small>Quick adjustment up to 5,000 km; enter any larger range below.</small><input aria-label="Maximum slant range (km)" type="range" min={1} max={5000} step={1} value={validRange(draft.max_range_km)?Math.min(5000,Number(draft.max_range_km)):1000} disabled={busy} onChange={e=>changeRange(e.target.value)}/></label><label>Custom range (km)<input aria-label="Custom range (km)" type="number" min={1} max={Number.MAX_SAFE_INTEGER} step={1} required value={draft.max_range_km} disabled={busy} onChange={e=>changeRange(e.target.value)}/></label></>}
        <p className="gs-note gs-elevation-hint">Unlimited removes the configured range filter; it does not guarantee RF communication.</p>
        {editing!==undefined&&<p className="gs-note gs-elevation-hint">Preview on the enabled cone when in scope. SAVE STATION applies the elevation mask and nominal range; CANCEL EDIT restores the stored value.</p>}
        {editing===undefined&&<label className="gs-toggle"><input type="checkbox" checked={draft.enabled} onChange={e=>setDraft({...draft,enabled:e.target.checked})}/> Enable on creation</label>}
        <button type="submit" disabled={busy||importBusy||!!bulkConfirmation||!loaded||(!draft.unlimited&&!validRange(draft.max_range_km))}>{editing===undefined?"ADD STATION":"SAVE STATION"}</button>
        {editing!==undefined&&<button type="button" disabled={busy||!!bulkConfirmation} onClick={reset}>CANCEL EDIT</button>}
      </form>
    </section></>;
  return <div className="ground-station-manager" role="region" aria-label="Ground station management">
    <nav className="gs-manager-tabs" aria-label="Ground station manager views"><button type="button" aria-pressed={tab==="managed"} disabled={busy||importBusy||!!bulkConfirmation} onClick={()=>{if(tab!=="managed")reset();setTab("managed");}}>MANAGED</button><button type="button" aria-pressed={tab==="catalogue"} disabled={busy||importBusy||!!bulkConfirmation} onClick={()=>{if(tab!=="catalogue")reset();setTab("catalogue");}}>CATALOGUE</button></nav>
    {tab==="catalogue"?<GroundStationCatalogue stations={stations} loaded={loaded} onSaved={onSaved} onImportBusy={setImportBusy} onRefresh={onRefresh} customEntry={editor} customBusy={busy}/>:<>
    {editing===undefined&&error&&<div className="sat-manager-error" role="alert">{error}</div>}
    {editing!==undefined&&editor}
    <div className="sat-manager-divider">GROUND STATIONS · {stations.length}</div><div className="gs-managed-filters"><label>Search managed stations<input value={query} disabled={busy||!!bulkConfirmation} onChange={e=>{setQuery(e.target.value);setPage(0);}} placeholder="Station name or ID"/></label><label>Managed provider<select aria-label="Managed provider" value={providerFilter} disabled={busy||!!bulkConfirmation} onChange={e=>{setProviderFilter(e.target.value);setPage(0);}}><option value="all">All providers</option>{providerOptions.map(p=><option key={p} value={p}>{p==="custom"?"Custom":p==="esa_estrack"?"ESA ESTRACK":p==="satnogs"?"SatNOGS":p}</option>)}</select></label><label>Activation<select aria-label="Activation" value={activationFilter} disabled={busy||!!bulkConfirmation} onChange={e=>{setActivationFilter(e.target.value);setPage(0);}}><option value="all">All states</option><option value="enabled">Enabled</option><option value="disabled">Disabled</option></select></label></div><div className="gs-managed-bulk" aria-label="Bulk managed station controls">
      <label>Bulk scope<select aria-label="Bulk scope" value={bulkScope} disabled={bulkDisabled} onChange={e=>setBulkScope(e.target.value==="all"?"all":"filtered")}><option value="filtered">Matching filters ({filtered.length})</option><option value="all">All registered ({stations.length})</option></select></label>
      <div className="gs-managed-bulk-actions"><button type="button" disabled={bulkDisabled||!bulkTargets.length} onClick={()=>beginBulk("activation",true)}>ENABLE ALL</button><button type="button" disabled={bulkDisabled||!bulkTargets.length} onClick={()=>beginBulk("activation",false)}>DISABLE ALL</button><button type="button" disabled={bulkDisabled||!bulkTargets.length} onClick={()=>beginBulk("volume",true)}>SHOW ALL VOLUMES</button><button type="button" disabled={bulkDisabled||!bulkTargets.length} onClick={()=>beginBulk("volume",false)}>HIDE ALL VOLUMES</button></div>
      {bulkConfirmation&&<section aria-label="Confirm managed bulk action" className="gs-catalogue-preview"><p>{bulkConfirmation.kind==="activation"?(bulkConfirmation.value?"Enable":"Disable"):(bulkConfirmation.value?"Show volumes for":"Hide volumes for")} {bulkConfirmation.ids.length} {bulkConfirmation.ids.length===1?"station":"stations"} ({bulkConfirmation.scope}, all pages)?</p>{bulkConfirmation.kind==="activation"&&bulkConfirmation.value&&<p className="gs-note">Enabling many stations increases contact prediction and rendering workload.</p>}<button type="button" disabled={busy} onClick={()=>void applyBulk()}>CONFIRM BULK ACTION</button><button type="button" disabled={busy} onClick={()=>setBulkConfirmation(null)}>CANCEL</button></section>}
      {bulkNotice&&<p role="status">{bulkNotice}</p>}
    </div><section className="gs-manager-list" aria-label="Registered ground stations">
      {loadError&&<div role="alert">{loadError} <button type="button" onClick={onRefresh}>RETRY</button></div>}
      {!loaded&&!loadError&&<p>Loading stations…</p>}
      {loaded&&!stations.length&&<p className="gs-note">No stations configured.</p>}
      {loaded&&stations.length>0&&!filtered.length&&<p className="gs-note">No matching managed stations.</p>}
      {visibleStations.map(s=><div className="gs-entry" key={s.id}><div><strong>{s.name}</strong><small>{s.latitude_deg.toFixed(3)}°, {s.longitude_deg.toFixed(3)}° · {s.enabled?"ENABLED":"DISABLED"}</small><small>MIN ELEVATION {isProviderStation(s)&&s.source_metadata?.reported_min_elevation_deg==null?"NOT SPECIFIED (0° GEOMETRIC)":`${s.min_elevation_deg}°`} · RANGE {s.max_range_km===null?(isProviderStation(s)?"NOT SPECIFIED":"UNLIMITED"):`${s.max_range_km.toLocaleString()} km`}</small>{isProviderStation(s)&&s.source_metadata?.altitude_policy==="reported_height_approximation"&&<small>HEIGHT {s.altitude_m} m · APPROXIMATE (SOURCE DATUM UNKNOWN)</small>}{isProviderStation(s)&&<small>{s.provider?.toUpperCase()} · {s.provider_station_id} · READ-ONLY{ s.source_metadata?.network?` · ${s.source_metadata.network}`:""}</small>}{isProviderStation(s)&&<details className="gs-managed-source"><summary>Source details</summary><CatalogueSourceDetails source={s.source_metadata} fetchedAt={s.source_fetched_at}/></details>}</div>
        <button type="button" className={`gs-activation ${s.enabled?"is-enabled":""}`} disabled={busy||!!bulkConfirmation} onClick={()=>void toggleStation(s)} aria-label={`${s.enabled?"Disable":"Enable"} ${s.name}`}>{s.enabled?"DISABLE":"ENABLE"}</button>
        <label className="gs-toggle"><input type="checkbox" aria-label={`Show volume for ${s.name}`} checked={!hiddenVolumes.has(s.id)} disabled={busy||!!bulkConfirmation} onChange={e=>onHiddenVolumeIds(e.target.checked?hiddenVolumeIds.filter(id=>id!==s.id):[...hiddenVolumeIds,s.id])}/> Volume</label>
        {!isProviderStation(s)&&<button type="button" disabled={busy||!!bulkConfirmation} onClick={()=>edit(s)} aria-label={`Edit ${s.name}`}>EDIT</button>}
        {confirmDelete===s.id?<><button type="button" disabled={busy||!!bulkConfirmation} onClick={()=>void remove(s.id)} aria-label={`Confirm delete ${s.name}`}>CONFIRM</button><button type="button" onClick={()=>setConfirmDelete(null)}>CANCEL</button></>:<button type="button" disabled={busy||!!bulkConfirmation} onClick={()=>setConfirmDelete(s.id)} aria-label={`Delete ${s.name}`}>DELETE</button>}
      </div>)}
    </section><div className="gs-managed-pagination"><button type="button" disabled={currentPage===0} onClick={()=>setPage(currentPage-1)}>PREVIOUS</button><span>{filtered.length?currentPage*pageSize+1:0}–{Math.min((currentPage+1)*pageSize,filtered.length)} / {filtered.length} · Page {currentPage+1}/{pageCount}</span><button type="button" disabled={currentPage+1>=pageCount} onClick={()=>setPage(currentPage+1)}>NEXT</button></div></>}
  </div>;
}
