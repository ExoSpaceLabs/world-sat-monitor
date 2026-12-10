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
