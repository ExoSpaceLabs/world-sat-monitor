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
export function importSelected(stations:CatalogueIdentity[],accept:boolean){
  return request<BulkResult>("/import-selected","POST",{stations,accept_approximate_height:accept});
}
export function importAll(provider:string,generation:string,accept:boolean){
  return request<BulkResult>("/"+encodeURIComponent(provider)+"/import-all","POST",{generation,confirm:true,accept_approximate_height:accept});
}
