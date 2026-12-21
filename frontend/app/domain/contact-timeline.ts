import type {ContactProducts,ContactProductRun,ContactProduct,ContactWindow} from "./contact";
import type {GroundStation} from "./ground-station";

export type TimelineSegment={start:number;end:number;kind:"covered"|"visible"|"stale"};
export type TimelineRow={
  station:GroundStation;status:"ready"|"pending"|"running"|"error"|"unavailable"|"stale";
  segments:TimelineSegment[];run:ContactProductRun|null;synthetic:boolean;
};
type Range={start:number;end:number};
function clipped(intervals:ContactWindow[],start:number,end:number):Range[]{
  return intervals.map(i=>({start:Math.max(start,Date.parse(i.start)),end:Math.min(end,Date.parse(i.end))}))
    .filter(i=>Number.isFinite(i.start)&&Number.isFinite(i.end)&&i.end>i.start);
}
function matchingGeometry(station:GroundStation,product:ContactProduct,products:ContactProducts){
  const source=products.stations.find(s=>s.id===station.id);
  return Boolean(source?.enabled&&station.enabled&&source.geometry_key===product.geometry_key&&
    source.latitude_deg===station.latitude_deg&&source.longitude_deg===(station.longitude_deg===180?-180:station.longitude_deg)&&
    source.altitude_m===station.altitude_m&&source.min_elevation_deg===station.min_elevation_deg&&
    source.max_range_km===(station.max_range_km??null));
}
/** Project existing backend half-open windows onto the displayed UTC interval.
 * Never infer visibility from missing coverage or from orbital geometry. */
export function timelineRows(stations:GroundStation[],products:ContactProducts|null,satelliteId:number|null,runId:string|null,start:number,end:number,wallTime:number):TimelineRow[]{
  const run=products?.runs.find(r=>r.satellite_id===satelliteId&&r.run_id===runId)??null;
  return stations.map(station=>{
    const row:TimelineRow={station,status:"unavailable",segments:[],run,synthetic:run?.is_mock??false};
    const product=products?.products.find(p=>p.station_id===station.id&&p.satellite_id===satelliteId&&p.run_id===runId);
    if(!products||!product||!run||!matchingGeometry(station,product,products))return row;
    row.status=product.status;
    if(product.status!=="ready")return row;
    const runStart=Date.parse(run.start_time),runEnd=Date.parse(run.end_time);
    if(!Number.isFinite(runStart)||!Number.isFinite(runEnd))return {...row,status:"unavailable"};
    const covered=clipped(product.coverage,Math.max(start,runStart),Math.min(end,runEnd));
    const expiry=run.is_mock?Infinity:Date.parse(run.valid_until??"");
    const stale=!run.is_mock&&(!Number.isFinite(expiry)||wallTime>=expiry||run.freshness==="stale"||run.freshness==="unknown");
    if(stale)return {...row,status:"stale",segments:covered.map(i=>({...i,kind:"stale"}))};
    const segments:TimelineSegment[]=[];
    for(const c of covered){
      const validEnd=Math.min(c.end,expiry);
      if(validEnd>c.start){
        segments.push({start:c.start,end:validEnd,kind:"covered"});
        for(const v of clipped(product.windows,c.start,validEnd))segments.push({...v,kind:"visible"});
      }
      const expiredStart=Math.max(c.start,expiry);
      if(c.end>expiredStart)segments.push({start:expiredStart,end:c.end,kind:"stale"});
    }
    return {...row,segments};
  });
}
