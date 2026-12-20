"use client";
import {useEffect,useRef,useState,type FormEvent,type ReactNode} from "react";
import type {GroundStation} from "../../domain/ground-station";
import {catalogueProviders,searchCatalogue,importCatalogueStation,catalogueStatus,importSelected,importAll,type BulkResult,type BulkProgress,type CatalogueProvider,type CatalogueStation} from "../../services/ground-station-catalogue-api";
import {CatalogueSourceDetails} from "./CatalogueSourceDetails";

const identity=(s:{provider?:string|null;provider_station_id?:string|null})=>JSON.stringify([s.provider,s.provider_station_id]);
type Props={customEntry:ReactNode;customBusy:boolean;stations:GroundStation[];loaded:boolean;onSaved:(s:GroundStation)=>void;onImportBusy:(busy:boolean)=>void;onRefresh:()=>void};
export function GroundStationCatalogue({stations,loaded,onSaved,onImportBusy,onRefresh,customEntry,customBusy}:Props){
  const [providers,setProviders]=useState<CatalogueProvider[]>([]);
  const [provider,setProvider]=useState("");
  const [capability,setCapability]=useState<"loading"|"ready"|"error">("loading");
  const [reason,setReason]=useState("");
  const [query,setQuery]=useState("");
  const [searched,setSearched]=useState("");
  const [results,setResults]=useState<CatalogueStation[]>([]);
  const [cursor,setCursor]=useState<string|null>(null);
  const [rejected,setRejected]=useState(0);
  const [selected,setSelected]=useState<string|null>(null);
  const [selection,setSelection]=useState<Map<string,CatalogueStation>>(new Map());
  const [pickerOpen,setPickerOpen]=useState(false);
  const [hasSearched,setHasSearched]=useState(false);
  const [accepted,setAccepted]=useState(false);
  const [bulkAccepted,setBulkAccepted]=useState(false);
  const [confirmation,setConfirmation]=useState<{mode:"selected"|"all";count:number;generation?:string}|null>(null);
  const [bulkResult,setBulkResult]=useState<BulkResult|null>(null);
  const [bulkProgress,setBulkProgress]=useState<BulkProgress|null>(null);
  const [showPreviews,setShowPreviews]=useState(false);
  const [searching,setSearching]=useState(false);
  const [importing,setImporting]=useState(false);
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  const [attempt,setAttempt]=useState(0);
  const requestRef=useRef<AbortController|null>(null);
  const mounted=useRef(false);
  const importLock=useRef(false);
  useEffect(()=>{
    mounted.current=true;
    return()=>{mounted.current=false;requestRef.current?.abort();};
  },[]);
  useEffect(()=>{
    const controller=new AbortController();
    catalogueProviders(controller.signal).then(data=>{
      if(controller.signal.aborted)return;
      setProviders(data.providers);setProvider(current=>current||data.providers[0]?.name||"custom");
      setReason(data.reason??"No external ground station catalogues available.");setCapability("ready");
    }).catch(err=>{if(!controller.signal.aborted){setReason(String(err instanceof Error?err.message:err));setCapability("error");setProvider(current=>current||"custom");}});
    return()=>controller.abort();
  },[attempt]);
  const clear=()=>{requestRef.current?.abort();setSearching(false);setSearched("");setResults([]);setCursor(null);setRejected(0);setSelected(null);setAccepted(false);setHasSearched(false);setError("");setNotice("");};
  const search=async(append:boolean)=>{
    if(!provider||provider==="custom"||importLock.current||(append&&!cursor))return;
    requestRef.current?.abort();
    const controller=new AbortController();requestRef.current=controller;
    const term=append?searched:query.trim();
    const next=append?cursor:null;
    setSearching(true);setError("");setNotice("");setPickerOpen(true);
    if(!append){setResults([]);setCursor(null);setRejected(0);setSearched(term);}
    try{
      const data=await searchCatalogue(provider,term,next,controller.signal);
      if(controller.signal.aborted)return;
      setResults(old=>{
        const combined=append?[...old,...data.stations]:data.stations;
        return Array.from(new Map(combined.map(s=>[identity(s),s])).values());
      });
      setCursor(data.next_cursor===next?null:data.next_cursor);
      setRejected(data.rejected_count);setHasSearched(true);
    }catch(err){if(!controller.signal.aborted)setError(err instanceof Error?err.message:String(err));}
    finally{if(!controller.signal.aborted)setSearching(false);}
  };
  const submit=(e:FormEvent)=>{e.preventDefault();void search(false);};
  const chosen=selected?(results.find(s=>identity(s)===selected)??selection.get(selected)):undefined;
  const toggleSelection=(s:CatalogueStation)=>setSelection(old=>{const next=new Map(old);const key=identity(s);if(next.has(key))next.delete(key);else next.set(key,s);return next;});
  const existing=new Set(stations.filter(s=>s.origin==="provider").map(identity));
  const approximate=chosen?.altitude_policy==="reported_height_approximation";
  const add=async()=>{
    if(!chosen||!chosen.importable||!loaded||customBusy||importLock.current||existing.has(identity(chosen))||(approximate&&!accepted))return;
    importLock.current=true;setImporting(true);onImportBusy(true);setError("");setNotice("");
    try{
      const saved=await importCatalogueStation(chosen.provider,chosen.provider_station_id,accepted);
      onSaved(saved);
      if(mounted.current){setNotice(`${saved.name} imported. ${saved.enabled?"Already enabled.":"Disabled until explicitly enabled in Managed."}`);setSelection(old=>{const next=new Map(old);next.delete(identity(chosen));return next;});setSelected(null);setAccepted(false);}
    }catch(err){if(mounted.current)setError(err instanceof Error?err.message:String(err));}
    finally{importLock.current=false;onImportBusy(false);if(mounted.current)setImporting(false);}
  };
  const bulkSupported=providers.some(p=>p.bulk_import);
  const beginBulk=async(mode:"selected"|"all")=>{
    if(importLock.current||customBusy||!loaded)return;
    setError("");setBulkAccepted(false);setBulkResult(null);setBulkProgress(null);setNotice("");
    if(mode==="selected"){setConfirmation({mode,count:selection.size});return;}
    importLock.current=true;setImporting(true);onImportBusy(true);
    try{
      const data=await catalogueStatus();
      const snapshot=data.providers.find(s=>s.provider===provider);
      if(!snapshot?.generation||!snapshot.station_count)throw new Error("Catalogue not synchronized.");
      if(mounted.current)setConfirmation({mode,count:snapshot.station_count,generation:snapshot.generation});
    }catch(e){if(mounted.current)setError(e instanceof Error?e.message:String(e));}
    finally{importLock.current=false;onImportBusy(false);if(mounted.current)setImporting(false);}
  };
  const executeBulk=async()=>{
    if(!confirmation||importLock.current)return;
    importLock.current=true;setImporting(true);onImportBusy(true);setError("");setBulkProgress(null);
    const report=(value:BulkProgress)=>{if(mounted.current)setBulkProgress(value);};
    try{
      const result=confirmation.mode==="all"?await importAll(provider,confirmation.generation!,bulkAccepted,report):await importSelected(Array.from(selection.values()).map(s=>({provider:s.provider,provider_station_id:s.provider_station_id})),bulkAccepted,report);
      onRefresh();
      if(mounted.current){setBulkResult(result);setConfirmation(null);setSelection(old=>{const next=new Map(old);for(const item of result.outcomes)if(item.status==="imported"||item.reason==="already_imported")next.delete(identity(item));return next;});setSelected(null);}
    }catch(e){onRefresh();if(mounted.current){setError(e instanceof Error?e.message:String(e));setConfirmation(null);}}
    finally{importLock.current=false;onImportBusy(false);if(mounted.current)setImporting(false);}
  };
  return <section className="gs-catalogue" aria-label="Ground station catalogue">
    <p className="gs-note">Browse or search an external catalogue. Imported definitions are read-only and initially disabled. Provider status is not RF availability.</p>
    {capability==="loading"&&<p role="status">Loading catalogue providers…</p>}
    {capability==="error"&&<div role="alert">{reason} <button type="button" onClick={()=>{setCapability("loading");setAttempt(n=>n+1);}}>RETRY</button></div>}
    {capability==="ready"&&!providers.length&&<p role="status">{reason}</p>}
    {capability!=="loading"&&<label className="gs-provider-select">Catalogue provider<select aria-label="Catalogue provider" value={provider} disabled={importing||!!confirmation||customBusy} onChange={e=>{clear();setConfirmation(null);setQuery("");setPickerOpen(false);setProvider(e.target.value);}}>{providers.map(p=><option key={p.name} value={p.name}>{p.label}</option>)}<option value="custom">Custom</option></select></label>}
    {provider==="custom"&&!confirmation&&!importing&&customEntry}
    {capability==="ready"&&providers.length>0&&(provider!=="custom"||selection.size>0||!!bulkResult||!!confirmation||!!error)&&<>
      {provider!=="custom"&&<form className="gs-catalogue-search" onSubmit={submit}>
        <label>Station name or ID<input value={query} maxLength={128} disabled={importing||!!confirmation} placeholder="Leave empty to browse" onChange={e=>{requestRef.current?.abort();setSearching(false);setQuery(e.target.value);setResults([]);setCursor(null);setHasSearched(false);setSelected(null);setAccepted(false);setRejected(0);setError("");}}/></label>
        <button type="submit" disabled={searching||importing||!!confirmation}>SEARCH</button>
        <button type="button" aria-expanded={pickerOpen} aria-controls="gs-catalogue-picker" disabled={importing||!!confirmation} onClick={()=>{if(pickerOpen){setPickerOpen(false);return;}setPickerOpen(true);if(!hasSearched)void search(false);}}>{pickerOpen?"CLOSE CATALOGUE":"BROWSE CATALOGUE"}</button>
      </form>}
      {searching&&<p role="status">Searching catalogue…</p>}
      {error&&<div role="alert" className="sat-manager-error">{error}</div>}
      {notice&&<p role="status">{notice}</p>}
      {hasSearched&&!searching&&!error&&!results.length&&<p role="status">No matching stations.</p>}
      {rejected>0&&<p className="gs-note">{rejected} source records could not be used.</p>}
      {pickerOpen&&<div id="gs-catalogue-picker" className="gs-catalogue-picker"><button type="button" disabled={importing||!!confirmation||searching||!results.length} onClick={()=>setSelection(old=>{const next=new Map(old);for(const s of results)next.set(identity(s),s);return next;})}>SELECT ALL LISTED ({results.length})</button><div className="gs-catalogue-results" aria-label="Catalogue results">
        {results.map(s=><div className="gs-entry" key={identity(s)}><input type="checkbox" aria-label={`Select ${s.name}`} checked={selection.has(identity(s))} disabled={importing||!!confirmation} onChange={()=>toggleSelection(s)}/><div><strong>{s.name}</strong><small>{s.provider.toUpperCase()} · ID {s.provider_station_id}</small><small>{s.latitude_deg.toFixed(3)}°, {s.longitude_deg.toFixed(3)}°</small>{existing.has(identity(s))&&<small>IMPORTED</small>}{!s.importable&&<small>HEIGHT UNAVAILABLE</small>}</div>
          <button type="button" disabled={searching||importing} aria-pressed={selected===identity(s)} aria-label={`Preview ${s.name}`} onClick={()=>{setSelected(identity(s));setAccepted(false);setError("");setNotice("");}}>PREVIEW</button>
        </div>)}
      </div>
      {cursor&&<button type="button" disabled={searching||importing||!!confirmation} onClick={()=>void search(true)}>MORE RESULTS</button>}</div>}
      <div className="gs-selection-summary"><span>{selection.size} selected</span><button type="button" disabled={importing||!!confirmation||!selection.size} onClick={()=>setSelection(new Map())}>CLEAR SELECTION</button></div>
      {selection.size>0&&<div className="gs-selected-list" aria-label="Selected stations">{Array.from(selection.values()).map(s=><div className="gs-entry" key={identity(s)}><div>{s.name}<small>{s.provider.toUpperCase()} · ID {s.provider_station_id}</small></div><button type="button" disabled={importing} onClick={()=>{setSelected(identity(s));setAccepted(false);}} aria-label={`Inspect selected ${s.name}`}>PREVIEW</button><button type="button" disabled={importing||!!confirmation} onClick={()=>toggleSelection(s)} aria-label={`Remove selected ${s.name}`}>REMOVE</button></div>)}</div>}
      {bulkSupported&&<div className="gs-bulk-actions"><button type="button" disabled={!loaded||importing||customBusy||!!confirmation||!selection.size} onClick={()=>void beginBulk("selected")}>IMPORT SELECTED ({selection.size})</button>{provider!=="custom"&&<button type="button" disabled={!loaded||importing||customBusy||!!confirmation||!providers.find(p=>p.name===provider)?.bulk_import} onClick={()=>void beginBulk("all")}>IMPORT ALL</button>}</div>}
      {selection.size>0&&<><button type="button" aria-expanded={showPreviews} onClick={()=>setShowPreviews(v=>!v)}>{showPreviews?"HIDE SELECTED PREVIEWS":"PREVIEW SELECTED"}</button>{showPreviews&&<div className="gs-selected-list" aria-label="Selected station previews">{Array.from(selection.values()).map(s=><details key={identity(s)} open={selection.size<=10}><summary>{s.name} · {s.provider}</summary><p>{s.latitude_deg}°, {s.longitude_deg}° · Height {s.altitude_m??"Unavailable"} m</p><p>Elevation: {s.min_elevation_deg??"Unspecified"} · Range: {s.max_range_km??"Unspecified"}</p><CatalogueSourceDetails source={s.source_metadata} fetchedAt={s.fetched_at}/></details>)}</div>}</>}
      {confirmation&&<section className="gs-catalogue-preview" aria-label="Confirm bulk import"><h3>Confirm {confirmation.mode==="all"?"entire "+provider+" catalogue":"selected stations"} import</h3><p>{confirmation.count.toLocaleString()} definitions will be processed. Existing identities are skipped; new stations remain inactive.</p><label className="gs-toggle"><input type="checkbox" checked={bulkAccepted} disabled={importing} onChange={e=>setBulkAccepted(e.target.checked)}/>Accept approximate geometric heights (source datum unknown). Otherwise affected stations are skipped.</label><button type="button" disabled={importing} onClick={()=>void executeBulk()}>{importing?"IMPORTING…":"CONFIRM IMPORT"}</button><button type="button" disabled={importing} onClick={()=>setConfirmation(null)}>CANCEL</button>{importing&&<div className="gs-bulk-progress"><progress aria-label="Bulk import progress" max={bulkProgress?.total||confirmation.count||1} value={bulkProgress?.processed??0}/><p role="status">{bulkProgress?`${bulkProgress.processed.toLocaleString()} / ${bulkProgress.total.toLocaleString()} processed · ${bulkProgress.imported.toLocaleString()} imported · ${bulkProgress.skipped.toLocaleString()} skipped · ${bulkProgress.failed.toLocaleString()} failed`:"Preparing catalogue import…"}</p></div>}</section>}
      {bulkResult&&<section className="gs-catalogue-preview" aria-label="Bulk import result"><p role="status">{bulkResult.imported} imported · {bulkResult.skipped} skipped · {bulkResult.failed} failed · {bulkResult.total} total</p><details><summary>Outcome details</summary><div className="gs-selected-list">{bulkResult.outcomes.map(o=><div key={identity(o)}>{o.provider} · {o.provider_station_id}: {o.status}{o.reason?" ("+o.reason+")":""}</div>)}</div></details></section>}
      {chosen&&<section className="gs-catalogue-preview" aria-label="Station preview">
        <h3>{chosen.name}</h3>
        <p className="gs-note">READ-ONLY PROVIDER DEFINITION</p>
        <dl><dt>Latitude / longitude</dt><dd>{chosen.latitude_deg}°, {chosen.longitude_deg}°</dd>
          <dt>Height</dt><dd>{chosen.altitude_m===null?"Unavailable":`${chosen.altitude_m} m`}{approximate&&chosen.altitude_m!==null?" · Approximate (source datum unknown)":""}</dd>
          <dt>Minimum elevation</dt><dd>{chosen.min_elevation_deg===null?"Not specified (0° geometric fallback)":`${chosen.min_elevation_deg}° reported`}</dd>
          <dt>Maximum slant range</dt><dd>{chosen.max_range_km===null?"Not specified (no geometric range constraint)":`${chosen.max_range_km} km reported`}</dd></dl>
        <CatalogueSourceDetails source={chosen.source_metadata} fetchedAt={chosen.fetched_at}/>
        <p className="gs-note">Geometric visibility only. These parameters do not guarantee RF communication.</p>
        {approximate&&chosen.importable&&!existing.has(identity(chosen))&&<label className="gs-toggle"><input type="checkbox" checked={accepted} disabled={importing} onChange={e=>setAccepted(e.target.checked)}/>Accept approximate geometric height (source datum unknown)</label>}
        {!chosen.importable&&<p role="status">Import unavailable: required height is missing.</p>}
        <button type="button" disabled={!loaded||importing||customBusy||!!confirmation||!chosen.importable||existing.has(identity(chosen))||(approximate&&!accepted)} onClick={()=>void add()}>{importing?"IMPORTING…":existing.has(identity(chosen))?"ALREADY IMPORTED":"IMPORT STATION"}</button>
      </section>}
    </>}
  </section>;
}
