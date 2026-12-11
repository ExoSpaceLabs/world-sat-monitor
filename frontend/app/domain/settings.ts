import type {Basemap} from "./types";

export const DEFAULT_THEMED_MAP_STYLE = {
  baseColor: "#041018",
  contrast: 0.18,
} as const;

export type PersistentMapSettings = {
  basemap: Basemap;
  themed_base_color: string;
  themed_contrast: number;
  space_environment: boolean;
  shadow_opacity: number;
  debug: boolean;
  time_scale: number;
  ground_stations_visible: boolean;
  ground_station_hidden_marker_ids: number[];
  ground_station_names_visible: boolean;
  ground_station_cones_visible: boolean;
  ground_station_contacts_visible: boolean;
  ground_station_hidden_cone_ids: number[];
  ground_station_volume_opacity: number;
  ground_station_render_extent_km: number;
};

export type OrbitTrackMode = "ground" | "orbit";
export type GroupMarkerPlacement = "orbit" | "nadir";

export type OrbitPathSettings = {
  enabled: boolean;
  mode: OrbitTrackMode;
  history_minutes: number;
  prediction_hours: number;
  resolution_seconds: number;
  refresh_seconds: number;
};

export type OrbitDisplaySettings = {
  direction_vector_enabled: boolean;
  position_update_ms: number;
  path: OrbitPathSettings;
};

export type GroupOrbitDisplaySettings = {
  marker_placement: GroupMarkerPlacement;
  show_satellite_names: boolean;
  direction_vector_enabled: boolean;
  position_update_ms: number;
  prediction_hours: number;
  step_seconds: number;
  refresh_seconds: number;
};

export type AppSettings = {
  version: number;
  map: PersistentMapSettings;
  orbit: OrbitDisplaySettings;
  group_orbit: GroupOrbitDisplaySettings;
};

export const DEFAULT_APP_SETTINGS: AppSettings = {
  version: 7,
  map: {
    basemap: "dark",
    themed_base_color: DEFAULT_THEMED_MAP_STYLE.baseColor,
    themed_contrast: DEFAULT_THEMED_MAP_STYLE.contrast,
    space_environment: true,
    shadow_opacity: 0.7,
    debug: false,
    time_scale: 1,
    ground_stations_visible: false,
    ground_station_hidden_marker_ids: [],
    ground_station_names_visible: true,
    ground_station_cones_visible: false,
    ground_station_contacts_visible: false,
    ground_station_hidden_cone_ids: [],
    ground_station_volume_opacity: 1,
    ground_station_render_extent_km: 5000,
  },
  orbit: {
    direction_vector_enabled: true,
    position_update_ms: 1000,
    path: {
      enabled: true,
      mode: "ground",
      history_minutes: 90,
      prediction_hours: 6,
      resolution_seconds: 60,
      refresh_seconds: 30,
    },
  },
  group_orbit: {
    marker_placement: "orbit",
    show_satellite_names: false,
    direction_vector_enabled: false,
    position_update_ms: 2000,
    prediction_hours: 3,
    step_seconds: 120,
    refresh_seconds: 60,
  },
};
