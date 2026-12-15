"use client";
import {useEffect,useRef,useState,type FormEvent} from "react";
import type {GroundStation} from "../../domain/ground-station";
import {catalogueProviders,searchCatalogue,importCatalogueStation,type CatalogueProvider,type CatalogueStation} from "../../services/ground-station-catalogue-api";
import {CatalogueSourceDetails} from "./CatalogueSourceDetails";

const identity=(s:{provider?:string|null;provider_station_id?:string|null})=>JSON.stringify([s.provider,s.provider_station_id]);
type Props={stations:GroundStation[];loaded:boolean;onSaved:(s:GroundStation)=>void;onImportBusy:(busy:boolean)=>void};
export function GroundStationCatalogue({stations,loaded,onSaved,onImportBusy}:Props){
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
      setProviders(data.providers);setProvider(data.providers[0]?.name??"");
      setReason(data.reason??"No external ground station catalogues available.");setCapability("ready");
    }).catch(err=>{if(!controller.signal.aborted){setReason(String(err instanceof Error?err.message:err));setCapability("error");}});
    return()=>controller.abort();
  },[attempt]);
  const clear=()=>{requestRef.current?.abort();setSearching(false);setSearched("");setResults([]);setCursor(null);setRejected(0);setSelected(null);setAccepted(false);setHasSearched(false);setError("");setNotice("");};
  const search=async(append:boolean)=>{
    if(!provider||importLock.current||(append&&!cursor))return;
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
    if(!chosen||!chosen.importable||!loaded||importLock.current||existing.has(identity(chosen))||(approximate&&!accepted))return;
    importLock.current=true;setImporting(true);onImportBusy(true);setError("");setNotice("");
    try{
      const saved=await importCatalogueStation(chosen.provider,chosen.provider_station_id,accepted);
      onSaved(saved);
      if(mounted.current){setNotice(`${saved.name} imported. ${saved.enabled?"Already enabled.":"Disabled until explicitly enabled in Managed."}`);setSelection(old=>{const next=new Map(old);next.delete(identity(chosen));return next;});setSelected(null);setAccepted(false);}
    }catch(err){if(mounted.current)setError(err instanceof Error?err.message:String(err));}
    finally{importLock.current=false;onImportBusy(false);if(mounted.current)setImporting(false);}
  };
  return <section className="gs-catalogue" aria-label="Ground station catalogue">
    <p className="gs-note">Browse or search an external catalogue. Imported definitions are read-only and initially disabled. Provider status is not RF availability.</p>
    {capability==="loading"&&<p role="status">Loading catalogue providers…</p>}
    {capability==="error"&&<div role="alert">{reason} <button type="button" onClick={()=>{setCapability("loading");setAttempt(n=>n+1);}}>RETRY</button></div>}
    {capability==="ready"&&!providers.length&&<p role="status">{reason}</p>}
    {capability==="ready"&&providers.length>0&&<>
      <form className="gs-catalogue-search" onSubmit={submit}>
        <label>Catalogue provider<select value={provider} disabled={importing} onChange={e=>{clear();setSelection(new Map());setQuery("");setPickerOpen(false);setProvider(e.target.value);}}>{providers.map(p=><option key={p.name} value={p.name}>{p.label}</option>)}</select></label>
        <label>Station name or ID<input value={query} maxLength={128} disabled={importing} placeholder="Leave empty to browse" onChange={e=>{requestRef.current?.abort();setSearching(false);setQuery(e.target.value);setResults([]);setCursor(null);setHasSearched(false);setSelected(null);setAccepted(false);setRejected(0);setError("");}}/></label>
        <button type="submit" disabled={searching||importing}>SEARCH</button>
        <button type="button" aria-expanded={pickerOpen} aria-controls="gs-catalogue-picker" disabled={importing} onClick={()=>{if(pickerOpen){setPickerOpen(false);return;}setPickerOpen(true);if(!hasSearched)void search(false);}}>{pickerOpen?"CLOSE CATALOGUE":"BROWSE CATALOGUE"}</button>
      </form>
      {searching&&<p role="status">Searching catalogue…</p>}
      {error&&<div role="alert" className="sat-manager-error">{error}</div>}
      {notice&&<p role="status">{notice}</p>}
      {hasSearched&&!searching&&!error&&!results.length&&<p role="status">No matching stations.</p>}
      {rejected>0&&<p className="gs-note">{rejected} source records could not be used.</p>}
      {pickerOpen&&<div id="gs-catalogue-picker" className="gs-catalogue-picker"><div className="gs-catalogue-results" aria-label="Catalogue results">
        {results.map(s=><div className="gs-entry" key={identity(s)}><input type="checkbox" aria-label={`Select ${s.name}`} checked={selection.has(identity(s))} disabled={importing} onChange={()=>toggleSelection(s)}/><div><strong>{s.name}</strong><small>{s.provider.toUpperCase()} · ID {s.provider_station_id}</small><small>{s.latitude_deg.toFixed(3)}°, {s.longitude_deg.toFixed(3)}°</small>{existing.has(identity(s))&&<small>IMPORTED</small>}{!s.importable&&<small>HEIGHT UNAVAILABLE</small>}</div>
          <button type="button" disabled={searching||importing} aria-pressed={selected===identity(s)} aria-label={`Preview ${s.name}`} onClick={()=>{setSelected(identity(s));setAccepted(false);setError("");setNotice("");}}>PREVIEW</button>
        </div>)}
      </div>
      {cursor&&<button type="button" disabled={searching||importing} onClick={()=>void search(true)}>MORE RESULTS</button>}</div>}
      <div className="gs-selection-summary"><span>{selection.size} selected</span><button type="button" disabled={importing||!selection.size} onClick={()=>setSelection(new Map())}>CLEAR SELECTION</button></div>
      {selection.size>0&&<div className="gs-selected-list" aria-label="Selected stations">{Array.from(selection.values()).map(s=><div className="gs-entry" key={identity(s)}><div>{s.name}</div><button type="button" disabled={importing} onClick={()=>{setSelected(identity(s));setAccepted(false);}} aria-label={`Inspect selected ${s.name}`}>PREVIEW</button><button type="button" disabled={importing} onClick={()=>toggleSelection(s)} aria-label={`Remove selected ${s.name}`}>REMOVE</button></div>)}</div>}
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
        <button type="button" disabled={!loaded||importing||!chosen.importable||existing.has(identity(chosen))||(approximate&&!accepted)} onClick={()=>void add()}>{importing?"IMPORTING…":existing.has(identity(chosen))?"ALREADY IMPORTED":"IMPORT STATION"}</button>
      </section>}
    </>}
  </section>;
}
