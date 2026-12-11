"use client";
import {useEffect,useMemo,useState} from "react";
import {productScopeKey,productRequestFromScope,selectProductLines,productNeedsRefresh,type ContactCapabilities,type ContactRenderFrame,type ContactLine,type ContactProducts} from "../../domain/contact";
import type {GroundStation} from "../../domain/ground-station";
import {getContactCapabilities,getContactProducts} from "../../services/contacts-api";

type Result={scope:string;products:ContactProducts|null;message:string};
const EMPTY:ContactLine[]=[];
const PENDING_REFRESH_MS=2000;
const ERROR_REFRESH_MS=5000;
export function useLiveContacts(stations:GroundStation[],frame:ContactRenderFrame|null,enabled:boolean){
  // Scope excludes the display timestamp and ECEF coordinates. Ordinary
  // position frames therefore never restart this product-loading effect.
  const scope=useMemo(()=>productScopeKey(stations,frame,enabled),[stations,frame,enabled]);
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
  useEffect(()=>{
    if(!scope||!capability?.available)return;
    const controller=new AbortController();
    const request=productRequestFromScope(scope);
    let timer:number|undefined;
    const later=(ms:number)=>{if(!controller.signal.aborted)timer=window.setTimeout(()=>void refresh(),ms);};
    async function refresh(){
      if(controller.signal.aborted)return;
      const pairs=request.station_ids.length*request.runs.length;
      if(request.station_ids.length>(capability?.max_stations??200)||request.runs.length>(capability?.max_satellites??512)||pairs>(capability?.max_pairs??4096)){
        setResult(old=>({scope,products:old?.products??null,message:"Contact selection exceeds runtime budget; reduce shown stations or displayed satellites."}));
        return;
      }
      try{
        const products=await getContactProducts(request,AbortSignal.any([controller.signal,AbortSignal.timeout(10000)]));
        if(controller.signal.aborted)return;
        setResult({scope,products,message:""});
        if(productNeedsRefresh(products))later(PENDING_REFRESH_MS);
      }catch(error){
        if(controller.signal.aborted)return;
        // Keep still-matching ready products during retry, rather than clear
        // valid lines simply because a cache read failed.
        setResult(old=>({scope,products:old?.products??null,message:error instanceof Error?error.message:String(error)}));
        later(ERROR_REFRESH_MS);
      }
    }
    later(0);
    return()=>{controller.abort();if(timer!==undefined)window.clearTimeout(timer);};
  },[scope,capability]);
  const products=result?.products??null;
  // Even before effect cleanup, current scope and exact run/geometry checks
  // reject hidden, disabled, stale and mismatched products synchronously.
  const lines=useMemo(()=>enabled&&scope&&products&&frame&&capability?.available?selectProductLines(products,stations,frame,Date.now()):EMPTY,[enabled,scope,products,frame,stations,capability]);
  const active=Boolean(scope&&capability?.available);
  const current=result?.scope===scope?result:null;
  const pending=current?.products?.products.filter(p=>p.status!=="ready"&&p.status!=="unavailable").length??0;
  const unavailable=current?.products?.products.filter(p=>p.status==="unavailable").length??0;
  const message=!enabled?"Disabled":!stations.length?"No shown stations":!scope?"Waiting for displayed orbital state":!capability?"Checking capability":!capability.available?capability.reason??"Unavailable":!current?"Loading contact products":current.message||
    `${lines.length} geometric contact${lines.length===1?"":"s"}${pending?` · ${pending} products pending`:""}${unavailable?` · ${unavailable} unavailable`:""}${lines.some(l=>l.synthetic)?" · synthetic fixture included":""}`;
  return {lines,message,active};
}
