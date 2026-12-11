import type {ContactCapabilities,ContactRequest,ContactSnapshot,ContactProductRequest,ContactProducts} from "../domain/contact";
async function request<T>(path:string,signal:AbortSignal,body?:ContactRequest|ContactProductRequest):Promise<T>{
  const response=await fetch("/api/v1/contacts/"+path,{cache:"no-store",signal,
    ...(body?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:{})});
  if(!response.ok){
    const error=await response.json().catch(()=>({detail:response.statusText}));
    throw new Error(typeof error.detail==="string"?error.detail:"Contact request failed ("+response.status+")");
  }
  return response.json() as Promise<T>;
}
export const getContactCapabilities=(signal:AbortSignal)=>request<ContactCapabilities>("capabilities",signal);
export const getContactSnapshot=(value:ContactRequest,signal:AbortSignal)=>request<ContactSnapshot>("current",signal,value);

export const getContactProducts=(value:ContactProductRequest,signal:AbortSignal)=>request<ContactProducts>("products",signal,value);
