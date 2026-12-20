import type {GroundStation, GroundStationInput} from "../domain/ground-station";

const ROOT = "/api/v1/ground-stations";
async function request<T>(path = "", method = "GET", data?: GroundStationInput | {enabled:boolean;station_ids?:number[]}): Promise<T> {
  const res = await fetch(ROOT+path,{method,cache:"no-store",headers:{"Content-Type":"application/json"},
    body:data===undefined?undefined:JSON.stringify(data)});
  if (!res.ok) {
    const payload = await res.json().catch(()=>({detail:null}));
    throw new Error(typeof payload.detail==="string"?payload.detail:JSON.stringify(payload.detail??`HTTP ${res.status}`));
  }
  return (res.status===204?undefined:await res.json()) as T;
}
export async function listGroundStations() { return (await request<{ground_stations:GroundStation[]}>()).ground_stations; }
export function saveGroundStation(value: GroundStationInput,id?:number) {
  return request<GroundStation>(id===undefined?"":"/"+id,id===undefined?"POST":"PUT",value);
}
export function deleteGroundStation(id:number) { return request<void>("/"+id,"DELETE"); }

export function setGroundStationEnabled(id:number,enabled:boolean) { return request<GroundStation>("/"+id+"/enabled","PATCH",{enabled}); }

export function setGroundStationsEnabled(stationIds:number[],enabled:boolean) {
  return request<{updated_ids:number[]}>("/bulk-enabled","PATCH",{station_ids:stationIds,enabled});
}
