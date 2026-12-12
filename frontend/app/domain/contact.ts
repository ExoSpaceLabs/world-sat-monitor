import type {GroundStation} from "./ground-station";

export type ContactCapabilities={available:boolean;reason?:string;max_stations?:number;max_satellites?:number;max_pairs?:number;max_monitored_satellites?:number};
export type ContactFrame={at:string;objects:{id:number;runId:string|null}[]};
export type ContactSource={run_id:string|null;freshness:string;is_mock:boolean};
export type ContactSnapshot={
  at:string;generated_at:string;model:string;rf_verified:boolean;
  requested_pairs:number;evaluated_pairs:number;
  missing_station_ids:number[];disabled_station_ids:number[];missing_satellite_ids:number[];
  stations:{id:number;name:string;latitude_deg:number;longitude_deg:number;altitude_m:number;min_elevation_deg:number;max_range_km:number|null;ecef_km:number[]}[];
  satellites:{id:number;name:string;norad_id:string|null;state_time:string|null;position_ecef_km:{x_ecef_km:number;y_ecef_km:number;z_ecef_km:number}|null;source:ContactSource;rejection:string|null}[];
  contacts:{station_id:number;satellite_id:number;visible:boolean;reason:string;azimuth_deg:number|null;elevation_deg:number|null;range_km:number|null;range_rate_km_s:number|null}[];
};
export type ContactRequest={station_ids:number[];satellite_ids:number[];at:string};
export type ContactLine={stationId:number;satelliteId:number;station:{lat:number;lon:number};target:[number,number,number];synthetic:boolean};

export function contactScopeKey(stations:GroundStation[],frame:ContactFrame|null,enabled:boolean):string {
  if(!enabled||!stations.length||!frame?.objects.length)return "";
  return JSON.stringify([stations.map(s=>[s.id,s.updated_at,s.latitude_deg,s.longitude_deg,s.altitude_m,s.min_elevation_deg,s.max_range_km]),frame]);
}

export function contactRequest(stations:GroundStation[],frame:ContactFrame):ContactRequest{
  return {station_ids:stations.filter(s=>s.enabled).map(s=>s.id),satellite_ids:[...new Set(frame.objects.map(o=>o.id))],at:frame.at};
}

export function selectContactLines(snapshot:ContactSnapshot,stations:GroundStation[],frame:ContactFrame):ContactLine[]{
  if(Date.parse(snapshot.at)!==Date.parse(frame.at))return [];
  const allowed=new Map(stations.filter(s=>s.enabled).map(s=>[s.id,s]));
  const objects=new Map(frame.objects.map(o=>[o.id,o]));
  const sourceStations=new Map(snapshot.stations.map(s=>[s.id,s]));
  const satellites=new Map(snapshot.satellites.map(s=>[s.id,s]));
  const result:ContactLine[]=[];
  for(const pair of snapshot.contacts){
    const station=allowed.get(pair.station_id),sourceStation=sourceStations.get(pair.station_id);
    const object=objects.get(pair.satellite_id),satellite=satellites.get(pair.satellite_id);
    if(!pair.visible||!station||!sourceStation||!object||!satellite?.position_ecef_km||satellite.rejection)continue;
    if(object.runId!==satellite.source.run_id||Date.parse(satellite.state_time??"")!==Date.parse(frame.at))continue;
    if(station.latitude_deg!==sourceStation.latitude_deg||station.longitude_deg!==sourceStation.longitude_deg||station.altitude_m!==sourceStation.altitude_m||station.min_elevation_deg!==sourceStation.min_elevation_deg||station.max_range_km!==sourceStation.max_range_km)continue;
    const {x_ecef_km:x,y_ecef_km:y,z_ecef_km:z}=satellite.position_ecef_km;
    if(![x,y,z].every(Number.isFinite))continue;
    result.push({stationId:station.id,satelliteId:satellite.id,station:{lat:station.latitude_deg,lon:station.longitude_deg},target:[x,y,z],synthetic:satellite.source.is_mock});
  }
  return result;
}


// The live frame contains coordinates already produced by the position API.
// No contact geometry or propagation is evaluated in the renderer.
export type ContactRenderFrame={at:string;objects:{id:number;runId:string|null;target:[number,number,number]|null}[]};
export type ContactWindow={start:string;end:string};
export type ContactProductRequest={station_ids:number[];runs:{satellite_id:number;run_id:string}[]};
export type ContactProductRun={
  satellite_id:number;run_id:string;is_mock:boolean;freshness:string;valid_until:string|null;
  generated_at:string;start_time:string;end_time:string;source_element_set_id:number|null;
};
export type ContactProduct={
  station_id:number;satellite_id:number;run_id:string;geometry_key:string;
  status:"ready"|"pending"|"running"|"error"|"unavailable";
  coverage:ContactWindow[];windows:ContactWindow[];completed_at:string|null;retry_at:string|null;
};
export type ContactProducts={
  generated_at:string;algorithm_version:string;model:string;rf_verified:boolean;
  stations:(Pick<GroundStation,"id"|"latitude_deg"|"longitude_deg"|"altitude_m"|"min_elevation_deg"|"max_range_km"|"enabled">&{geometry_key:string})[];
  runs:ContactProductRun[];products:ContactProduct[];
  missing_station_ids:number[];disabled_station_ids:number[];unavailable_run_ids:string[];excluded_satellite_ids:number[];
};
type ScopeStation=[number,number,number,number,number,number|null];
type ProductScope={stations:ScopeStation[];runs:ContactProductRequest["runs"]};
export function productScopeKey(stations:GroundStation[],frame:ContactRenderFrame|null,enabled:boolean):string{
  if(!enabled||!frame)return "";
  const eligible:ScopeStation[]=stations.filter(s=>s.enabled).map(s=>[s.id,s.latitude_deg,s.longitude_deg===180?-180:s.longitude_deg,s.altitude_m,s.min_elevation_deg,s.max_range_km??null]);
  eligible.sort((a,b)=>a[0]-b[0]);
  const runs=frame.objects.filter(o=>o.runId!==null&&o.target!==null).map(o=>({satellite_id:o.id,run_id:o.runId!})).sort((a,b)=>a.satellite_id-b.satellite_id);
  if(!eligible.length||!runs.length)return "";
  return JSON.stringify({stations:eligible,runs} satisfies ProductScope);
}
export function productRequestFromScope(scope:string):ContactProductRequest{
  const value=JSON.parse(scope) as ProductScope;
  return {station_ids:value.stations.map(s=>s[0]),runs:value.runs};
}
export function ecefTarget(position:{x_ecef_km?:number;y_ecef_km?:number;z_ecef_km?:number}|null|undefined):[number,number,number]|null{
  if(!position)return null;
  const {x_ecef_km:x,y_ecef_km:y,z_ecef_km:z}=position;
  return typeof x==="number"&&typeof y==="number"&&typeof z==="number"&&[x,y,z].every(Number.isFinite)?[x,y,z]:null;
}
// Products contain sorted, nonoverlapping, half-open backend intervals.
// Binary search is presentation-time membership, not visibility computation.
function containsTime(intervals:ContactWindow[],at:number):boolean{
  let lo=0,hi=intervals.length;
  while(lo<hi){
    const mid=(lo+hi)>>>1;
    if(Date.parse(intervals[mid].start)<=at)lo=mid+1;else hi=mid;
  }
  return lo>0&&at<Date.parse(intervals[lo-1].end);
}
export function selectProductLines(products:ContactProducts,stations:GroundStation[],frame:ContactRenderFrame,wallTime:number):ContactLine[]{
  const at=Date.parse(frame.at);
  if(!Number.isFinite(at)||!Number.isFinite(wallTime))return [];
  const allowed=new Map(stations.filter(s=>s.enabled).map(s=>[s.id,s]));
  const sourceStations=new Map(products.stations.map(s=>[s.id,s]));
  const runs=new Map(products.runs.map(r=>[r.run_id,r]));
  const objects=new Map(frame.objects.map(o=>[o.id,o]));
  const lines:ContactLine[]=[];
  for(const p of products.products){
    if(p.status!=="ready")continue;
    const s=allowed.get(p.station_id),source=sourceStations.get(p.station_id);
    const object=objects.get(p.satellite_id),run=runs.get(p.run_id);
    if(!s||!source?.enabled||!object?.target||!run||object.runId!==p.run_id||run.satellite_id!==object.id)continue;
    if(p.geometry_key!==source.geometry_key||s.latitude_deg!==source.latitude_deg||
      (s.longitude_deg===180?-180:s.longitude_deg)!==source.longitude_deg||
      s.altitude_m!==source.altitude_m||s.min_elevation_deg!==source.min_elevation_deg||
      (s.max_range_km??null)!==source.max_range_km)continue;
    if(!run.is_mock){
      const expiry=Date.parse(run.valid_until??"");
      if(!Number.isFinite(expiry)||Math.max(at,wallTime)>=expiry||run.freshness==="unknown"||run.freshness==="stale")continue;
    }
    if(!containsTime(p.coverage,at)||!containsTime(p.windows,at)||!object.target.every(Number.isFinite))continue;
    lines.push({stationId:s.id,satelliteId:object.id,station:{lat:s.latitude_deg,lon:s.longitude_deg},target:object.target,synthetic:run.is_mock});
  }
  return lines;
}
export function productNeedsRefresh(products:ContactProducts):boolean{
  return products.products.some(p=>p.status==="pending"||p.status==="running"||p.status==="error");
}


export type ContactAdmission={max_monitored_satellites:number;satellite_ids:number[]};

export function admittedContactFrame(frame:ContactRenderFrame|null,admission:ContactAdmission|null):ContactRenderFrame|null{
  if(!frame||!admission)return null;
  const admitted=new Set(admission.satellite_ids);
  return {...frame,objects:frame.objects.filter(o=>admitted.has(o.id))};
}

export function batchProductRequests(request:ContactProductRequest,maxSatellites:number,maxPairs:number):ContactProductRequest[]{
  const perBatch=Math.max(1,Math.min(maxSatellites,Math.floor(maxPairs/request.station_ids.length)));
  const batches:ContactProductRequest[]=[];
  for(let i=0;i<request.runs.length;i+=perBatch)batches.push({station_ids:request.station_ids,runs:request.runs.slice(i,i+perBatch)});
  return batches;
}

export function mergeProductResponses(parts:ContactProducts[]):ContactProducts{
  if(!parts.length)throw Error("Missing contact product response");
  const latest=parts[parts.length-1];
  const unique=<T,K>(items:T[],key:(item:T)=>K)=>[...new Map(items.map(item=>[key(item),item])).values()];
  // A station edited during a multi-batch read must not accidentally validate
  // a product from the older physical generation. Geometry keys are checked
  // again by selectProductLines against the merged station records.
  return {...latest,
    stations:unique(parts.flatMap(p=>p.stations),s=>s.id),
    runs:unique(parts.flatMap(p=>p.runs),r=>r.run_id),
    products:unique(parts.flatMap(p=>p.products),p=>p.run_id+":"+p.station_id),
    missing_station_ids:[...new Set(parts.flatMap(p=>p.missing_station_ids))],
    disabled_station_ids:[...new Set(parts.flatMap(p=>p.disabled_station_ids))],
    unavailable_run_ids:[...new Set(parts.flatMap(p=>p.unavailable_run_ids))],
    excluded_satellite_ids:[...new Set(parts.flatMap(p=>p.excluded_satellite_ids))],
  };
}
