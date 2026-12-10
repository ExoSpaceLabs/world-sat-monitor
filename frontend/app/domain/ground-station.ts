export type GroundStationInput = {
  name: string;
  latitude_deg: number;
  longitude_deg: number;
  altitude_m: number;
  min_elevation_deg: number;
  enabled: boolean;
};
export type GroundStation = GroundStationInput & {id: number; created_at: string; updated_at: string};
