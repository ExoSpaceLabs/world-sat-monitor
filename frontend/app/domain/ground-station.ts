export type GroundStationInput = {
  name: string;
  latitude_deg: number;
  longitude_deg: number;
  altitude_m: number;
  min_elevation_deg: number;
  max_range_km?: number | null;
  enabled: boolean;
};
// Sites remains custom-only; absent origin on legacy responses means custom.
export type StationSourceMetadata = {
  source_url?: string; source_version?: string|null; operator?: string|null; network?: string|null;
  operational_status?: string|null; altitude_datum?: string|null; altitude_policy?: string; reported_min_elevation_deg?: number|null;
  reported_max_range_km?: number|null; elevation_policy?: string; range_policy?: string;
  provider_metadata?: Record<string,unknown>;
};
export type GroundStation = GroundStationInput & {max_range_km:number|null; id: number; created_at: string; updated_at: string;
  origin?:"custom"|"provider"; provider?:string|null; provider_station_id?:string|null; source_fetched_at?:string|null; source_metadata?:StationSourceMetadata};
export function isProviderStation(station:GroundStation):boolean {
  return station.origin==="provider";
}

// Display eligibility is independent of cone rendering and physical visibility.
// A station behind the globe is still logically shown; camera occlusion is not
// an operational contact criterion. Future analysis may select stations directly.
export function selectShownStations(stations:GroundStation[],markersVisible:boolean,hiddenMarkerIds:number[]):GroundStation[]{
  if(!markersVisible)return [];
  const hidden=new Set(hiddenMarkerIds);
  return stations.filter(station=>station.enabled&&!hidden.has(station.id));
}
