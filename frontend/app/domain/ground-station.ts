export type GroundStationInput = {
  name: string;
  latitude_deg: number;
  longitude_deg: number;
  altitude_m: number;
  min_elevation_deg: number;
  max_range_km?: number | null;
  enabled: boolean;
};
export type GroundStation = GroundStationInput & {max_range_km:number|null; id: number; created_at: string; updated_at: string};

// Display eligibility is independent of cone rendering and physical visibility.
// A station behind the globe is still logically shown; camera occlusion is not
// an operational contact criterion. Future analysis may select stations directly.
export function selectShownStations(stations:GroundStation[],markersVisible:boolean,hiddenMarkerIds:number[]):GroundStation[]{
  if(!markersVisible)return [];
  const hidden=new Set(hiddenMarkerIds);
  return stations.filter(station=>station.enabled&&!hidden.has(station.id));
}
