"use client";
import {useEffect,useMemo,useState} from "react";
import {contactRequest,contactScopeKey,selectContactLines,type ContactFrame,type ContactLine,type ContactSnapshot} from "../../domain/contact";
import type {GroundStation} from "../../domain/ground-station";
import {getContactCapabilities,getContactSnapshot} from "../../services/contacts-api";

type Result={key:string;snapshot:ContactSnapshot|null;message:string};
const EMPTY:ContactLine[]=[];
export function useLiveContacts(stations:GroundStation[],frame:ContactFrame|null,enabled:boolean){
  const key=useMemo(()=>contactScopeKey(stations,frame,enabled),[stations,frame,enabled]);
  const [capability,setCapability]=useState<{available:boolean;reason?:string;max_stations?:number;max_satellites?:number;max_pairs?:number}|null>(null);
  const [result,setResult]=useState<Result|null>(null);
  // Capability check is once per enabled session, not per position sample.
  useEffect(()=>{
    if(!enabled)return;
    const controller=new AbortController();
    void getContactCapabilities(AbortSignal.any([controller.signal,AbortSignal.timeout(5000)]))
      .then(value=>{if(!controller.signal.aborted)setCapability(value);})
      .catch(error=>{if(!controller.signal.aborted)setCapability({available:false,reason:error instanceof Error?error.message:String(error)});});
    return()=>controller.abort();
  },[enabled]);
  useEffect(()=>{
    if(!key||!frame||!capability?.available)return;
    const request=contactRequest(stations,frame);
    if(!request.station_ids.length||!request.satellite_ids.length)return;
    const controller=new AbortController();
    const pairs=request.station_ids.length*request.satellite_ids.length;
    // Explicit budget error: never silently drop selected stations/satellites.
    if(request.station_ids.length>(capability.max_stations??200)||request.satellite_ids.length>(capability.max_satellites??512)||pairs>(capability.max_pairs??4096)){
      queueMicrotask(()=>{if(!controller.signal.aborted)setResult({key,snapshot:null,message:"Contact selection exceeds runtime budget; reduce shown stations or displayed satellites."});});
      return()=>controller.abort();
    }
    void getContactSnapshot(request,AbortSignal.any([controller.signal,AbortSignal.timeout(3000)]))
      .then(snapshot=>{if(!controller.signal.aborted)setResult({key,snapshot,message:""});})
      .catch(error=>{if(!controller.signal.aborted)setResult({key,snapshot:null,message:error instanceof Error?error.message:String(error)});});
    return()=>controller.abort();
  },[key,frame,stations,capability]);
  // Reject obsolete responses synchronously on the render that changes scope or
  // position frame, even before effect cleanup has cancelled the old request.
  const snapshot=enabled&&key&&result?.key===key&&capability?.available?result.snapshot:null;
  const lines=useMemo(()=>snapshot&&frame?selectContactLines(snapshot,stations,frame):EMPTY,[snapshot,frame,stations]);
  const message=!enabled?"Disabled":!stations.length?"No shown stations":!frame?.objects.length?"Waiting for displayed orbital state":!capability?"Checking capability":!capability.available?capability.reason??"Unavailable":result?.key!==key?"Calculating":result.message||`${lines.length} geometric contact${lines.length===1?"":"s"} · ${snapshot?.evaluated_pairs??0} evaluated pairs${lines.some(l=>l.synthetic)?" · synthetic fixture included":""}`;
  return {lines,message};
}
