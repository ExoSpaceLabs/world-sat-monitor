"use client";
import {useEffect,useMemo,useRef,useState} from "react";
import {contactRequest,contactScopeKey,selectContactLines,type ContactCapabilities,type ContactFrame,type ContactLine,type ContactSnapshot} from "../../domain/contact";
import type {GroundStation} from "../../domain/ground-station";
import {getContactCapabilities,getContactSnapshot} from "../../services/contacts-api";

type Result={key:string;snapshot:ContactSnapshot|null;message:string};
const EMPTY:ContactLine[]=[];
const MIN_REQUEST_INTERVAL_MS=250;
export function useLiveContacts(stations:GroundStation[],frame:ContactFrame|null,enabled:boolean){
  const key=useMemo(()=>contactScopeKey(stations,frame,enabled),[stations,frame,enabled]);
  const scope=useMemo(()=>contactScopeKey(stations,frame?{at:"",objects:frame.objects}:null,enabled),[stations,frame,enabled]);
  const latest=useRef({key,frame,stations});
  useEffect(()=>{latest.current={key,frame,stations};},[key,frame,stations]);
  const [capability,setCapability]=useState<ContactCapabilities|null>(null);
  const [result,setResult]=useState<Result|null>(null);
  useEffect(()=>{
    if(!enabled)return;
    const controller=new AbortController();
    void getContactCapabilities(AbortSignal.any([controller.signal,AbortSignal.timeout(5000)]))
      .then(value=>{if(!controller.signal.aborted)setCapability(value);})
      .catch(error=>{if(!controller.signal.aborted)setCapability({available:false,reason:error instanceof Error?error.message:String(error)});});
    return()=>controller.abort();
  },[enabled]);
  // One request at a time for the stable selected scope. New position frames
  // coalesce rather than spawning overlapping requests at high display rates.
  useEffect(()=>{
    if(!scope||!capability?.available)return;
    const controller=new AbortController();
    let inFlight=false,lastKey="",lastStart=0,retryAt=0;
    const refresh=async()=>{
      const next=latest.current;
      if(controller.signal.aborted||inFlight||!next.key||!next.frame||Date.now()-lastStart<MIN_REQUEST_INTERVAL_MS)return;
      if(next.key===lastKey&&(!retryAt||Date.now()<retryAt))return;
      const request=contactRequest(next.stations,next.frame);
      if(!request.station_ids.length||!request.satellite_ids.length)return;
      lastKey=next.key;lastStart=Date.now();retryAt=0;
      const pairs=request.station_ids.length*request.satellite_ids.length;
      if(request.station_ids.length>(capability.max_stations??200)||request.satellite_ids.length>(capability.max_satellites??512)||pairs>(capability.max_pairs??4096)){
        if(!controller.signal.aborted)setResult({key:next.key,snapshot:null,message:"Contact selection exceeds runtime budget; reduce shown stations or displayed satellites."});
        return;
      }
      inFlight=true;
      try{
        const snapshot=await getContactSnapshot(request,AbortSignal.any([controller.signal,AbortSignal.timeout(3000)]));
        if(!controller.signal.aborted&&latest.current.key===next.key)setResult({key:next.key,snapshot,message:""});
      }catch(error){
        retryAt=Date.now()+3000;
        if(!controller.signal.aborted&&latest.current.key===next.key)setResult({key:next.key,snapshot:null,message:error instanceof Error?error.message:String(error)});
      }finally{inFlight=false;}
    };
    // Timer avoids synchronous state updates in the effect, with bounded cadence.
    const first=window.setTimeout(()=>void refresh(),0);
    const timer=window.setInterval(()=>void refresh(),100);
    return()=>{controller.abort();window.clearTimeout(first);window.clearInterval(timer);setResult(null);};
  },[scope,capability]);
  const snapshot=enabled&&key&&result?.key===key&&capability?.available?result.snapshot:null;
  const lines=useMemo(()=>snapshot&&frame?selectContactLines(snapshot,stations,frame):EMPTY,[snapshot,frame,stations]);
  const active=Boolean(scope&&capability?.available);
  const missing=snapshot?Math.max(0,snapshot.requested_pairs-snapshot.evaluated_pairs):0;
  const message=!enabled?"Disabled":!stations.length?"No shown stations":!frame?.objects.length?"Waiting for displayed orbital state":!capability?"Checking capability":!capability.available?capability.reason??"Unavailable":result?.key!==key?"Calculating":result.message||`${lines.length} geometric contact${lines.length===1?"":"s"} · ${snapshot?.evaluated_pairs??0} evaluated pairs${missing?` · ${missing} unavailable/excluded`:""}${lines.some(l=>l.synthetic)?" · synthetic fixture included":""}`;
  return {lines,message,active};
}
