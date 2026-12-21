"use client";
import {useEffect,useMemo,useState} from "react";
import {admittedContactFrame,batchProductRequests,mergeProductResponses,productScopeKey,productRequestFromScope,selectProductLines,productNeedsRefresh,type ContactAdmission,type ContactCapabilities,type ContactRenderFrame,type ContactLine,type ContactProducts} from "../../domain/contact";
import type {GroundStation} from "../../domain/ground-station";
import {getContactCapabilities,getContactAdmission,getBoundedContactProducts,requestContactAnalysis} from "../../services/contacts-api";

type Result={scope:string;products:ContactProducts|null;message:string};
const EMPTY:ContactLine[]=[];
const PENDING_REFRESH_MS=2000;
const ERROR_REFRESH_MS=5000;
const ADMISSION_REFRESH_MS=15000;
const CLIENT_BATCH_PAIRS=1024;
export function useLiveContacts(stations:GroundStation[],frame:ContactRenderFrame|null,enabled:boolean,analysisDemand=false){
  const [capability,setCapability]=useState<ContactCapabilities|null>(null);
  const [admission,setAdmission]=useState<ContactAdmission|null>(null);
  const [admissionError,setAdmissionError]=useState("");
  const [result,setResult]=useState<Result|null>(null);
  const eligible=useMemo(()=>admittedContactFrame(frame,admission),[frame,admission]);
  // The key changes with allocation/geometry/run changes, never orbital frames.
  const scope=useMemo(()=>productScopeKey(stations,eligible,enabled),[stations,eligible,enabled]);
  useEffect(()=>{
    if(!enabled)return;
    const controller=new AbortController();
    void getContactCapabilities(AbortSignal.any([controller.signal,AbortSignal.timeout(5000)]))
      .then(value=>{if(!controller.signal.aborted)setCapability(value);})
      .catch(error=>{if(!controller.signal.aborted)setCapability({available:false,reason:error instanceof Error?error.message:String(error)});});
    return()=>controller.abort();
  },[enabled]);
  const admissionEnabled=enabled&&stations.length>0&&capability?.available===true;
  useEffect(()=>{
    if(!admissionEnabled)return;
    const controller=new AbortController();
    let timer:number|undefined;
    async function refresh(){
      try{
        const value=await getContactAdmission(AbortSignal.any([controller.signal,AbortSignal.timeout(5000)]));
        if(!controller.signal.aborted){setAdmission(value);setAdmissionError("");}
      }catch(error){
        if(!controller.signal.aborted){setAdmission(null);setAdmissionError(error instanceof Error?error.message:String(error));}
      }
      if(!controller.signal.aborted)timer=window.setTimeout(()=>void refresh(),ADMISSION_REFRESH_MS);
    }
    void refresh();
    return()=>{controller.abort();if(timer!==undefined)window.clearTimeout(timer);};
  },[admissionEnabled]);
  useEffect(()=>{
    if(!scope||!capability?.available)return;
    const controller=new AbortController();
    const request=productRequestFromScope(scope);
    let timer:number|undefined;
    const later=(ms:number)=>{if(!controller.signal.aborted)timer=window.setTimeout(()=>void refresh(),ms);};
    const batches=batchProductRequests(request,capability.max_satellites??512,Math.min(CLIENT_BATCH_PAIRS,capability.max_pairs??4096));
    const completed=new Map<number,ContactProducts>();
    let nextDemand=0;
    async function refresh(){
      if(controller.signal.aborted)return;
      if(request.station_ids.length>(capability?.max_stations??200)||request.runs.length>(capability?.max_monitored_satellites??1000)){
        setResult(old=>({scope,products:old?.scope===scope?old.products:null,message:"Contact selection exceeds runtime budget; reduce shown stations."}));
        return;
      }
      try{
        if(analysisDemand&&performance.now()>=nextDemand){
          await requestContactAnalysis(request,AbortSignal.any([controller.signal,AbortSignal.timeout(5000)]));
          nextDemand=performance.now()+20000;
        }
        if(controller.signal.aborted)return;
        for(let i=0;i<batches.length;i++){
          const cached=completed.get(i);
          if(cached&&!productNeedsRefresh(cached))continue;
          const parts=await getBoundedContactProducts(batches[i],AbortSignal.any([controller.signal,AbortSignal.timeout(30000)]));
          if(controller.signal.aborted)return;
          completed.set(i,mergeProductResponses(parts));
        }
        const products=mergeProductResponses([...completed.values()]);
        setResult({scope,products,message:""});
        if(productNeedsRefresh(products))later(PENDING_REFRESH_MS);
      }catch(error){
        if(controller.signal.aborted)return;
        setResult(old=>({scope,products:old?.scope===scope?old.products:null,message:error instanceof Error?error.message:String(error)}));
        later(ERROR_REFRESH_MS);
      }
    }
    later(0);
    return()=>{controller.abort();if(timer!==undefined)window.clearTimeout(timer);};
  },[scope,capability,analysisDemand]);
  const products=result?.products??null;
  const lines=useMemo(()=>enabled&&scope&&products&&eligible&&capability?.available?selectProductLines(products,stations,eligible,Date.now()):EMPTY,[enabled,scope,products,eligible,stations,capability]);
  const active=Boolean(scope&&capability?.available);
  const current=result?.scope===scope?result:null;
  const pending=current?.products?.products.filter(p=>p.status!=="ready"&&p.status!=="unavailable").length??0;
  const unavailable=current?.products?.products.filter(p=>p.status==="unavailable").length??0;
  const excluded=frame&&admission?frame.objects.length-(eligible?.objects.length??0):0;
  const limit=admission?.max_monitored_satellites??1000;
  const suffix=excluded?` · ${excluded} displayed satellites outside contact allocation (global max ${limit})`:"";
  const message=!enabled?"Disabled":!stations.length?"No shown stations":!capability?"Checking capability":!capability.available?capability.reason??"Unavailable":admissionError?"Contact allocation unavailable: "+admissionError:!admission?"Loading contact allocation":!scope?("No admitted orbital state"+suffix):!current?"Loading contact products"+suffix:current.message||
    `${lines.length} geometric contact${lines.length===1?"":"s"}${pending?` · ${pending} products pending`:""}${unavailable?` · ${unavailable} unavailable`:""}${lines.some(l=>l.synthetic)?" · synthetic fixture included":""}${suffix}`;
  return {lines,message,active,products:current?.products??null,productError:current?.message??admissionError,capability,admission,scope};
}
