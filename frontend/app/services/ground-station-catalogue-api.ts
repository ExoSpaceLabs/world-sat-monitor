import type {GroundStation,StationSourceMetadata} from "../domain/ground-station";

export type CatalogueProvider={name:string;label:string;licence:string;licence_source:string;bulk_import:boolean};
export type CatalogueStation={
  provider:string;provider_station_id:string;name:string;latitude_deg:number;longitude_deg:number;
  altitude_m:number|null;altitude_policy:string;min_elevation_deg:number|null;max_range_km:number|null;
  fetched_at:string;source_url:string;source_metadata:StationSourceMetadata;importable:boolean;
};
export type CataloguePage={stations:CatalogueStation[];next_cursor:string|null;rejected_count:number};
const ROOT="/api/v1/ground-station-catalogue";
async function request<T>(path:string,method="GET",data?:object,signal?:AbortSignal):Promise<T>{
  const res=await fetch(ROOT+path,{method,signal,cache:"no-store",headers:{"Content-Type":"application/json"},
    body:data===undefined?undefined:JSON.stringify(data)});
  if(!res.ok){
    const value=await res.json().catch(()=>({detail:null}));
    throw new Error(typeof value.detail==="string"?value.detail:`Catalogue request failed (HTTP ${res.status})`);
  }
  return await res.json() as T;
}
export function catalogueProviders(signal?:AbortSignal){
  return request<{providers:CatalogueProvider[];reason?:string}>("/providers","GET",undefined,signal);
}
export function searchCatalogue(provider:string,query:string,cursor:string|null,signal?:AbortSignal){
  const params=new URLSearchParams({q:query,limit:"25"});
  if(cursor!==null)params.set("cursor",cursor);
  return request<CataloguePage>("/"+encodeURIComponent(provider)+"/search?"+params,"GET",undefined,signal);
}
export function importCatalogueStation(provider:string,id:string,acceptApproximateHeight:boolean){
  return request<GroundStation>("/"+encodeURIComponent(provider)+"/import","POST",
    {provider_station_id:id,accept_approximate_height:acceptApproximateHeight});
}

export type CatalogueStatus={
  provider:string;generation:string|null;refreshed_at:string|null;station_count:number|null;
  rejected_count:number|null;status:"pending"|"running"|"ready"|"error";
  requested_at:string|null;started_at:string|null;finished_at:string|null;last_error:string|null;stale:boolean;
};
export function catalogueStatus(signal?:AbortSignal){
  return request<{providers:CatalogueStatus[]}>("/status","GET",undefined,signal);
}
export function refreshCatalogues(provider?:string,signal?:AbortSignal){
  return request<{requested:string[]}>(provider?"/"+encodeURIComponent(provider)+"/refresh":"/refresh","POST",undefined,signal);
}

export type CatalogueIdentity={provider:string;provider_station_id:string};
export type BulkOutcome=CatalogueIdentity&{status:"imported"|"skipped"|"failed";reason:string|null};
export type BulkResult={total:number;imported:number;skipped:number;failed:number;outcomes:BulkOutcome[]};
export type BulkProgress={total:number;processed:number;imported:number;skipped:number;failed:number};

export async function readBulkProgress(response:Response,onProgress:(value:BulkProgress)=>void):Promise<BulkResult>{
  if(!response.ok){
    const value=await response.json().catch(()=>({detail:null}));
    throw new Error(typeof value.detail==="string"?value.detail:`Catalogue request failed (HTTP ${response.status})`);
  }
  if(!response.body||!response.headers.get("content-type")?.includes("application/x-ndjson")){
    throw new Error("Catalogue progress response unavailable; refresh Managed before retrying.");
  }
  const reader=response.body.getReader(),decoder=new TextDecoder();
  let buffer="",previous:BulkProgress|undefined,result:BulkResult|undefined;
  const validCounts=(value:BulkProgress)=>
    [value.total,value.processed,value.imported,value.skipped,value.failed].every(n=>Number.isSafeInteger(n)&&n>=0)&&
    value.processed<=value.total&&value.imported+value.skipped+value.failed===value.processed;
  const consume=(line:string)=>{
    const event=JSON.parse(line);
    if(result)throw new Error("Unexpected data after catalogue import result.");
    if(event.type==="error")throw new Error(event.detail);
    if(event.type==="progress"){
      const progress:BulkProgress=event;
      if(!validCounts(progress)||(previous&&(previous.total!==progress.total||progress.processed<previous.processed||
        progress.imported<previous.imported||progress.skipped<previous.skipped||progress.failed<previous.failed))){
        throw new Error("Invalid catalogue progress.");
      }
      previous=progress;
      onProgress(progress);
    }else if(event.type==="result"){
      const value:BulkResult=event.result;
      if(!previous||previous.processed!==previous.total||value.total!==previous.total||
        value.imported!==previous.imported||value.skipped!==previous.skipped||value.failed!==previous.failed||
        !Array.isArray(value.outcomes)||value.outcomes.length!==value.total){
        throw new Error("Incomplete catalogue import result; refresh Managed before retrying.");
      }
      result=value;
    }else throw new Error("Unknown catalogue progress event.");
  };
  try{
    while(true){
      const {done,value}=await reader.read();
      buffer+=decoder.decode(value,{stream:!done});
      const lines=buffer.split("\n");buffer=lines.pop()??"";
      for(const line of lines)if(line.trim())consume(line);
      if(done)break;
    }
    if(buffer.trim()||!result)throw new Error("Catalogue import interrupted; refresh Managed before retrying.");
    return result;
  }finally{
    await reader.cancel().catch(()=>{});
    reader.releaseLock();
  }
}
async function requestBulk(path:string,data:object,onProgress:(value:BulkProgress)=>void){
  const res=await fetch(ROOT+path+"?stream=true",{method:"POST",cache:"no-store",
    headers:{"Content-Type":"application/json","Accept":"application/x-ndjson"},body:JSON.stringify(data)});
  return readBulkProgress(res,onProgress);
}
export function importSelected(stations:CatalogueIdentity[],accept:boolean,onProgress:(value:BulkProgress)=>void){
  return requestBulk("/import-selected",{stations,accept_approximate_height:accept},onProgress);
}
export function importAll(provider:string,generation:string,accept:boolean,onProgress:(value:BulkProgress)=>void){
  return requestBulk("/"+encodeURIComponent(provider)+"/import-all",{generation,confirm:true,accept_approximate_height:accept},onProgress);
}
