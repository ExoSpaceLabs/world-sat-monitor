import type {GroundStation} from "./ground-station";

export type ContactCapabilities={available:boolean;reason?:string;max_stations?:number;max_satellites?:number;max_pairs?:number};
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
