"use client";
import {useEffect,useRef,useState} from "react";
import {catalogueProviders,catalogueStatus,refreshCatalogues,type CatalogueProvider,type CatalogueStatus} from "../../services/ground-station-catalogue-api";

export function CatalogueSettings(){
  const [providers,setProviders]=useState<CatalogueProvider[]>([]);
  const [status,setStatus]=useState<CatalogueStatus[]>([]);
  const [loaded,setLoaded]=useState(false);
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  const [busy,setBusy]=useState(false);
  const lock=useRef(false);
  const lifetime=useRef<AbortController|null>(null);
  useEffect(()=>{
    const controller=new AbortController();lifetime.current=controller;
    let timer:ReturnType<typeof setTimeout>;
    async function poll(){
      try{
        const data=await catalogueProviders(controller.signal);
        if(controller.signal.aborted)return;
        setProviders(data.providers);
        if(data.providers.length){
          const next=await catalogueStatus(controller.signal);
          if(controller.signal.aborted)return;
          setStatus(next.providers);
        }else setStatus([]);
        setLoaded(true);setError("");
      }catch(e){if(!controller.signal.aborted)setError(e instanceof Error?e.message:String(e));}
      finally{if(!controller.signal.aborted)timer=setTimeout(()=>void poll(),2000);}
    }
    void poll();
    return()=>{controller.abort();clearTimeout(timer);};
  },[]);
  const refresh=async(provider?:string)=>{
    if(lock.current)return;
    const controller=lifetime.current;
    if(!controller||controller.signal.aborted)return;
    lock.current=true;setBusy(true);setNotice("");setError("");
    try{
      const data=await refreshCatalogues(provider,controller.signal);
      if(controller.signal.aborted)return;
      setNotice("Refresh requested for "+data.requested.length+" catalogue(s).");
      const next=await catalogueStatus(controller.signal);
      if(!controller.signal.aborted)setStatus(next.providers);
    }catch(e){if(!controller.signal.aborted)setError(e instanceof Error?e.message:String(e));}
    finally{lock.current=false;if(!controller.signal.aborted)setBusy(false);}
  };
  const running=(s?:CatalogueStatus)=>s?.status==="running"||Boolean(s?.status==="pending"&&s.requested_at);
  return <section className="gs-catalogue-settings" aria-label="Ground station catalogue maintenance">
    <h3>GROUND STATION CATALOGUES</h3>
    <p className="gs-note">Refresh local catalogue definitions without changing imported or enabled stations. ESTRACK revalidates its packaged version; SatNOGS downloads current source data.</p>
    {!loaded&&!error&&<p role="status">Loading catalogue status…</p>}
    {error&&<p role="alert">{error}</p>}
    {loaded&&!providers.length&&<p className="gs-note">External catalogues unavailable in this deployment.</p>}
    {providers.map(p=>{
      const s=status.find(value=>value.provider===p.name);
      return <div key={p.name} className="gs-catalogue-status-row">
        <strong>{p.label}</strong><span>{s?.status==="pending"&&!s.requested_at?"NOT SYNCHRONIZED":s?.status.toUpperCase()??"UNKNOWN"}{s?.generation&&s.stale?" · STALE":""}</span>
        <small>Stations: {s?.station_count?.toLocaleString()??"—"} · Rejected: {s?.rejected_count??"—"}</small>
        <small>Last successful refresh: {s?.refreshed_at?new Date(s.refreshed_at).toLocaleString():"Never"}</small>
        {s?.last_error&&<small role="alert">{s.last_error}{s.generation?" · Previous catalogue retained.":""}</small>}
        <button type="button" disabled={busy||running(s)} aria-label={"Refresh "+p.label} onClick={()=>void refresh(p.name)}>REFRESH</button>
      </div>;
    })}
    {providers.length>0&&<button type="button" disabled={busy||status.some(running)} onClick={()=>void refresh()}>REFRESH ALL CATALOGUES</button>}
    {notice&&<p role="status">{notice}</p>}
  </section>;
}
