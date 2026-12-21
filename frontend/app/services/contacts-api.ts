import type {ContactCapabilities,ContactRequest,ContactSnapshot,ContactProductRequest,ContactProducts,ContactAdmission} from "../domain/contact";
class ContactHttpError extends Error{constructor(message:string,readonly status:number){super(message);}}
async function request<T>(path:string,signal:AbortSignal,body?:ContactRequest|ContactProductRequest):Promise<T>{
  const response=await fetch("/api/v1/contacts/"+path,{cache:"no-store",signal,
    ...(body?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:{})});
  if(!response.ok){
    const error=await response.json().catch(()=>({detail:response.statusText}));
    throw new ContactHttpError(typeof error.detail==="string"?error.detail:"Contact request failed ("+response.status+")",response.status);
  }
  return response.json() as Promise<T>;
}
export const getContactCapabilities=(signal:AbortSignal)=>request<ContactCapabilities>("capabilities",signal);
export const getContactSnapshot=(value:ContactRequest,signal:AbortSignal)=>request<ContactSnapshot>("current",signal,value);

export const getContactProducts=(value:ContactProductRequest,signal:AbortSignal)=>request<ContactProducts>("products",signal,value);

export const getContactAdmission=(signal:AbortSignal)=>request<ContactAdmission>("admission",signal);

// A dense trajectory may exceed the server's interval-record budget even
// within a bounded pair count. Bisect read-only batches rather than drop
// satellites or change the backend's physical model.
export async function getBoundedContactProducts(value:ContactProductRequest,signal:AbortSignal):Promise<ContactProducts[]>{
  try{return [await getContactProducts(value,signal)];}
  catch(error){
    if(!(error instanceof ContactHttpError)||error.status!==413)throw error;
    if(value.runs.length>1){
      const mid=Math.ceil(value.runs.length/2);
      const left=await getBoundedContactProducts({...value,runs:value.runs.slice(0,mid)},signal);
      return [...left,...await getBoundedContactProducts({...value,runs:value.runs.slice(mid)},signal)];
    }
    if(value.station_ids.length>1){
      const mid=Math.ceil(value.station_ids.length/2);
      const left=await getBoundedContactProducts({...value,station_ids:value.station_ids.slice(0,mid)},signal);
      return [...left,...await getBoundedContactProducts({...value,station_ids:value.station_ids.slice(mid)},signal)];
    }
    throw error;
  }
}

export const requestContactAnalysis=(value:ContactProductRequest,signal:AbortSignal)=>request<{leased_pairs:number;lease_seconds:number}>("analysis-demand",signal,value);
