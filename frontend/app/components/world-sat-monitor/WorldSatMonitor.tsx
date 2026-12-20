"use client";

import Link from "next/link";
import {AnalysisWorkspace} from "../analysis/AnalysisWorkspace";
import {useCallback, useEffect, useMemo, useRef, useState} from "react";
import {SpaceBackground} from "../background/SpaceBackground";
import {DayNightLayer, type ShadowDebugState} from "../day-night/DayNightLayer";
import {GlobeMap} from "../globe/GlobeMap";
import {GroupPanel} from "../groups/GroupPanel";
import {GroundStationLayer} from "../ground-stations/GroundStationLayer";
import {GroundStationConeLayer} from "../ground-stations/GroundStationConeLayer";
import {GroundStationPanel} from "../ground-stations/GroundStationPanel";
import {GroundStationContactLayer} from "../ground-stations/GroundStationContactLayer";
import {contactPlacement} from "../../domain/contact-geometry";
import {useLiveContacts} from "../ground-stations/useLiveContacts";
import {ecefTarget,type ContactRenderFrame} from "../../domain/contact";
import {selectShownStations,type GroundStation} from "../../domain/ground-station";
import {listGroundStations} from "../../services/ground-stations-api";
import {GroupSatelliteLayer} from "../groups/GroupSatelliteLayer";
import {OrbitSettingsPanel} from "../satellite/OrbitSettingsPanel";
import type {OrbitDebugState} from "../satellite/OrbitTrackLayer";
import {SatelliteLayer} from "../satellite/SatelliteLayer";
import {DetailsPanel, SatelliteManager, SatellitePanel} from "../satellite/SatellitePanel";
import {MapSettingsPanel} from "../settings/MapSettingsPanel";
import {SettingsPanel,type SettingsTab} from "../settings/SettingsPanel";
import {GroundStationSettings} from "../settings/GroundStationSettings";
import {ANALYSIS_MIN_ZOOM, analysisViewportZoom, INITIAL_UTC, INITIAL_VIEW, normalizeLongitude, type SceneOrientation} from "../../domain/scene";
import {
  EARTH_RADIUS_KM,
  MOCK_SATELLITE,
  type GroupPosition,
  type ManagedSatellite,
  type Satellite,
  type SatelliteGroup,
  type SatelliteTrackPoint,
} from "../../domain/satellite";
import {
  DEFAULT_APP_SETTINGS,
  type AppSettings,
  type GroupOrbitDisplaySettings,
  type OrbitDisplaySettings,
} from "../../domain/settings";
import {DEFAULT_BASEMAP, DEFAULT_SCENE_OPTIONS, type Basemap, type MapSession, type MapState, type SceneOptions} from "../../domain/types";
import {getSolarState} from "../../domain/solar";
import {
  getAppSettings,
  getSatelliteGroupPositions,
  getSatellitePosition,
  getSatelliteTrack,
  listManagedSatellites,
  listSatelliteGroups,
  releaseSatelliteGroupDisplay,
  requestSatelliteGroupDisplay,
  saveAppSettings,
} from "../../services/worldsat-api";

type SimulationClock = {initialized: boolean; realAnchorMs: number; simulationAnchorMs: number; scale: number};
type RotationReason = "active" | "follow" | "zoom";
type ApiState = "connecting" | "online" | "offline";
type PersistenceState = "loading" | "saved" | "saving" | "error";
type DisplayTarget = {kind: "satellite"; noradId: string} | {kind: "group"; groupId: number};

const NORMAL_SIMULATION_TICK_MS = 250;
const ACCELERATED_SIMULATION_TICK_MS = 33;
const SETTINGS_SAVE_DEBOUNCE_MS = 250;
const SATELLITE_LIST_REFRESH_MS = 5000;
const GROUP_LIST_REFRESH_MS = 5000;

const EMPTY_ORBIT_DEBUG: OrbitDebugState = {
  error: null,
  headingVertices: 0,
  historyVertices: 0,
  predictionVertices: 0,
  ready: false,
  shaderVariant: "--",
};

function formatCoordinate(value: number, positive: string, negative: string) {
  return `${Math.abs(value).toFixed(3)}° ${value >= 0 ? positive : negative}`;
}

function BasemapCredit({basemap}: {basemap: Basemap}) {
  if (basemap === "satellite") return <>Imagery © <a href="https://www.esri.com/" target="_blank" rel="noreferrer">Esri</a> & providers · Overlays © OpenStreetMap</>;
  if (basemap === "street") return <>© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap contributors</a></>;
  return <>Tiles © <a href="https://www.esri.com/" target="_blank" rel="noreferrer">Esri</a> & providers</>;
}

export function WorldSatMonitor({workspace = "globe"}: {workspace?: "globe" | "analysis"}) {
  const [resetKey, setResetKey] = useState(0);
  const [timeResetKey, setTimeResetKey] = useState(0);
  const [timeScale, setTimeScale] = useState(1);
  const [objectsOpen, setObjectsOpen] = useState(workspace === "globe");
  const [groupsOpen, setGroupsOpen] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(workspace === "globe");
  const [satelliteManagerOpen, setSatelliteManagerOpen] = useState(false);
  const [settingsOpen,setSettingsOpen] = useState(false);
  const [settingsTab,setSettingsTab] = useState<SettingsTab>("map");
  const [elevationPreview,setElevationPreview] = useState<{id:number;elevation:number;range:number|null}|null>(null);
  const [groundStations,setGroundStations] = useState<GroundStation[]>([]);
  const [groundStationsLoaded,setGroundStationsLoaded] = useState(false);
  const [groundStationsError,setGroundStationsError] = useState<string|null>(null);
  const [groundStationsRefresh,setGroundStationsRefresh] = useState(0);
  const [mapState, setMapState] = useState<MapState>("loading");
  const [mapSession, setMapSession] = useState<MapSession | null>(null);
  const globeHostRef = useRef<HTMLDivElement>(null);
  const viewportCameraRef = useRef<{
    map: MapSession["map"]; workspace: "globe" | "analysis"; width: number; height: number; mainZoom: number;
  } | null>(null);
  useEffect(() => {
    if (!mapSession || !globeHostRef.current) return;
    const {map} = mapSession;
    const host = globeHostRef.current;
    const applyViewport = () => {
      const width = host.clientWidth, height = host.clientHeight;
      if (!width || !height) return;
      let state = viewportCameraRef.current;
      if (!state || state.map !== map) {
        state = {map, workspace: "globe", width: 0, height: 0, mainZoom: map.getZoom()};
        viewportCameraRef.current = state;
      }
      const changedWorkspace = state.workspace !== workspace;
      const changedSize = state.width !== width || state.height !== height;
      if (changedWorkspace && workspace === "analysis") state.mainZoom = map.getZoom();
      map.resize();
      if (workspace === "analysis" && (changedWorkspace || changedSize)) {
        map.stop();
        map.setMinZoom(ANALYSIS_MIN_ZOOM);
        map.jumpTo({zoom: analysisViewportZoom(width, height, map.getCenter().lat)});
      } else if (changedWorkspace) {
        map.stop();
        map.setMinZoom(0);
        map.jumpTo({zoom: state.mainZoom});
      }
      state.workspace = workspace;
      state.width = width;
      state.height = height;
    };
    applyViewport();
    const observer = new ResizeObserver(applyViewport);
    observer.observe(host);
    return () => observer.disconnect();
  }, [mapSession, workspace]);
  const [basemap, setBasemap] = useState<Basemap>(DEFAULT_BASEMAP);
  const [scene, setScene] = useState<SceneOptions>({...DEFAULT_SCENE_OPTIONS});
  const [followSatellite, setFollowSatellite] = useState(false);
  const [managedSatellites, setManagedSatellites] = useState<ManagedSatellite[]>([]);
  const [satelliteGroups, setSatelliteGroups] = useState<SatelliteGroup[]>([]);
  const [displayTarget, setDisplayTarget] = useState<DisplayTarget>({kind: "satellite", noradId: MOCK_SATELLITE.norad});
  const [groupPositions, setGroupPositions] = useState<GroupPosition[]>([]);
  const [singleContactFrame,setSingleContactFrame]=useState<(ContactRenderFrame&{noradId:string})|null>(null);
  const [groupContactFrame,setGroupContactFrame]=useState<(ContactRenderFrame&{groupId:number})|null>(null);
  const [selectedNoradId, setSelectedNoradId] = useState(MOCK_SATELLITE.norad);
  const [satellite, setSatellite] = useState<Satellite>(MOCK_SATELLITE);
  const [satelliteTrack, setSatelliteTrack] = useState<SatelliteTrackPoint[]>([]);
  const [satelliteIsMock, setSatelliteIsMock] = useState(true);
  const [positionInterpolated, setPositionInterpolated] = useState(false);
  const [positionReady, setPositionReady] = useState(false);
  const [effectivePathResolution, setEffectivePathResolution] = useState<number | null>(null);
  const [apiState, setApiState] = useState<ApiState>("connecting");
  const [persistenceState, setPersistenceState] = useState<PersistenceState>("loading");
  const [appSettings, setAppSettings] = useState<AppSettings>(DEFAULT_APP_SETTINGS);
  // Shared station eligibility for marker, cone and future live contact requests.
  const shownGroundStations=useMemo(()=>selectShownStations(groundStations,appSettings.map.ground_stations_visible,[]),[groundStations,appSettings.map.ground_stations_visible]);
  const coneStations=useMemo(()=>satelliteManagerOpen&&elevationPreview?shownGroundStations.map(station=>station.id===elevationPreview.id?{...station,min_elevation_deg:elevationPreview.elevation,max_range_km:elevationPreview.range}:station):shownGroundStations,[shownGroundStations,satelliteManagerOpen,elevationPreview]);
  const [settingsLoaded, setSettingsLoaded] = useState(false);
  const [now, setNow] = useState(INITIAL_UTC);
  const nowRef = useRef(INITIAL_UTC);
  const selectedNoradRef = useRef(MOCK_SATELLITE.norad);
  const lastGroupIdRef = useRef<number | null>(null);
  const settingsSaveTimerRef = useRef<number | null>(null);
  const simulationClockRef = useRef<SimulationClock>({initialized: false, realAnchorMs: 0, simulationAnchorMs: 0, scale: 1});
  const [shadowDebug, setShadowDebug] = useState<ShadowDebugState>({ready: false, triangleCount: 0});
  const [orbitDebug, setOrbitDebug] = useState<OrbitDebugState>(EMPTY_ORBIT_DEBUG);
  const [orientation, setOrientation] = useState<SceneOrientation>({longitude: INITIAL_VIEW.center[0], inertialLongitude: INITIAL_VIEW.center[0], earthRotationDegrees: 0, cameraLockedToEarth: false, latitude: INITIAL_VIEW.center[1], zoom: INITIAL_VIEW.zoom, bearing: INITIAL_VIEW.bearing, pitch: INITIAL_VIEW.pitch});
  const [rotationReason, setRotationReason] = useState<RotationReason>("active");

  const displayedSatelliteNoradId = displayTarget.kind === "satellite" ? displayTarget.noradId : null;
  const displayedGroupId = displayTarget.kind === "group" ? displayTarget.groupId : null;
  const displayedGroup = useMemo(
    () => displayedGroupId === null ? null : satelliteGroups.find((group) => group.id === displayedGroupId) ?? null,
    [displayedGroupId, satelliteGroups],
  );
  const displayedManagedSatellite = useMemo(
    () => displayedSatelliteNoradId === null ? null : managedSatellites.find((item) => item.norad_id === displayedSatelliteNoradId) ?? null,
    [displayedSatelliteNoradId, managedSatellites],
  );
  const pathActive = displayTarget.kind === "satellite"
    && appSettings.orbit.path.enabled
    && (appSettings.orbit.path.history_minutes > 0 || appSettings.orbit.path.prediction_hours > 0);
  const activeDisplaySatellites = useMemo(
    () => managedSatellites.filter((item) => item.active && item.norad_id),
    [managedSatellites],
  );

  const applyTimeScale = useCallback((scale: number) => {
    const nextScale = Math.max(0, scale);
    const realTimestamp = Date.now();
    const state = simulationClockRef.current;
    const simulationTimestamp = state.initialized
      ? state.simulationAnchorMs + (realTimestamp - state.realAnchorMs) * state.scale
      : realTimestamp;
    simulationClockRef.current = {initialized: true, realAnchorMs: realTimestamp, simulationAnchorMs: simulationTimestamp, scale: nextScale};
    setTimeScale(nextScale);
    const nextNow = new Date(simulationTimestamp);
    nowRef.current = nextNow;
    setNow(nextNow);
  }, []);

  const scheduleSettingsSave = useCallback((next: AppSettings) => {
    if (settingsSaveTimerRef.current !== null) window.clearTimeout(settingsSaveTimerRef.current);
    setPersistenceState("saving");
    settingsSaveTimerRef.current = window.setTimeout(() => {
      void saveAppSettings(next)
        .then(() => { setPersistenceState("saved"); setApiState("online"); })
        .catch(() => { setPersistenceState("error"); setApiState("offline"); });
    }, SETTINGS_SAVE_DEBOUNCE_MS);
  }, []);

  const updateSettings = useCallback((next: AppSettings) => {
    setAppSettings(next);
    scheduleSettingsSave(next);
  }, [scheduleSettingsSave]);

  const selectDisplayedSatellite = useCallback((noradId: string) => {
    if (!noradId) return;
    const changedSatellite = selectedNoradRef.current !== noradId;
    selectedNoradRef.current = noradId;
    setSelectedNoradId(noradId);
    setDisplayTarget({kind: "satellite", noradId});
    setFollowSatellite(false);
    setPositionReady(false);
    setSingleContactFrame(null);
    setPositionInterpolated(false);
    setGroupPositions([]);
    setGroupContactFrame(null);
    setOrbitDebug(EMPTY_ORBIT_DEBUG);
    if (changedSatellite) {
      setSatelliteTrack([]);
      setEffectivePathResolution(null);
    }
  }, []);

  const refreshManagedSatellites = useCallback(async () => {
    const loaded = await listManagedSatellites();
    setManagedSatellites(loaded);
    if (!loaded.some((item) => item.norad_id === selectedNoradRef.current)) {
      const active = loaded.filter((item) => item.active && item.norad_id);
      const mock = active.find((item) => item.norad_id === MOCK_SATELLITE.norad);
      const fallback = mock?.norad_id ?? active[0]?.norad_id;
      if (fallback) selectDisplayedSatellite(fallback);
    }
    setApiState("online");
  }, [selectDisplayedSatellite]);

  const refreshSatelliteGroups = useCallback(async () => {
    const loaded = await listSatelliteGroups();
    setSatelliteGroups(loaded);
    const validIds = new Set(loaded.map((group) => group.id));
    if (lastGroupIdRef.current !== null && !validIds.has(lastGroupIdRef.current)) lastGroupIdRef.current = null;
    setDisplayTarget((current) => current.kind === "group" && !validIds.has(current.groupId)
      ? {kind: "satellite", noradId: selectedNoradRef.current}
      : current);
    setApiState("online");
  }, []);

  const refreshCatalogState = useCallback(async () => {
    await Promise.all([refreshManagedSatellites(), refreshSatelliteGroups()]);
  }, [refreshManagedSatellites, refreshSatelliteGroups]);

  useEffect(() => () => {
    if (settingsSaveTimerRef.current !== null) window.clearTimeout(settingsSaveTimerRef.current);
  }, []);

  useEffect(() => {
    let cancelled = false;
    void getAppSettings().then((loaded) => {
      if (cancelled) return;
      setAppSettings(loaded);
      setBasemap(loaded.map.basemap);
      setScene({spaceEnvironment: loaded.map.space_environment, shadowOpacity: loaded.map.shadow_opacity, debug: loaded.map.debug});
      applyTimeScale(loaded.map.time_scale);
      setSettingsLoaded(true);
      setPersistenceState("saved");
      setApiState("online");
    }).catch(() => {
      if (!cancelled) {
        setSettingsLoaded(true);
        setPersistenceState("error");
        setApiState("offline");
      }
    });
    return () => { cancelled = true; };
  }, [applyTimeScale]);

  useEffect(() => {
    if (!settingsLoaded) return;
    let cancelled = false;
    const refresh = async () => {
      try { await refreshManagedSatellites(); }
      catch { if (!cancelled) setApiState("offline"); }
    };
    void refresh();
    const interval = window.setInterval(refresh, SATELLITE_LIST_REFRESH_MS);
    return () => { cancelled = true; window.clearInterval(interval); };
  }, [refreshManagedSatellites, settingsLoaded]);

  useEffect(() => {
    if (!settingsLoaded) return;
    let cancelled = false;
    const refresh = async () => {
      try { await refreshSatelliteGroups(); }
      catch { if (!cancelled) setApiState("offline"); }
    };
    void refresh();
    const interval = window.setInterval(refresh, GROUP_LIST_REFRESH_MS);
    return () => { cancelled = true; window.clearInterval(interval); };
  }, [refreshSatelliteGroups, settingsLoaded]);

  useEffect(() => {
    const realNow = Date.now();
    if (!simulationClockRef.current.initialized) {
      simulationClockRef.current = {initialized: true, realAnchorMs: realNow, simulationAnchorMs: realNow, scale: 1};
    }
    const tick = () => {
      const state = simulationClockRef.current;
      const realTimestamp = Date.now();
      const simulationTimestamp = state.simulationAnchorMs + (realTimestamp - state.realAnchorMs) * state.scale;
      const nextNow = new Date(simulationTimestamp);
      nowRef.current = nextNow;
      setNow(nextNow);
    };
    tick();
    const clock = window.setInterval(tick, timeScale > 1 ? ACCELERATED_SIMULATION_TICK_MS : NORMAL_SIMULATION_TICK_MS);
    return () => window.clearInterval(clock);
  }, [timeScale]);

  useEffect(() => {
    if (!settingsLoaded || !displayedSatelliteNoradId) return;
    let cancelled = false;
    let inFlight = false;
    const refresh = async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        const result = await getSatellitePosition(displayedSatelliteNoradId, nowRef.current);
        if (!cancelled) {
          setSatellite(result.satellite);
          setSingleContactFrame({at:result.stateTime,objects:[{id:result.satelliteId,runId:result.runId,target:result.positionEcef}],noradId:displayedSatelliteNoradId});
          setSatelliteIsMock(result.isMock);
          setPositionInterpolated(result.interpolated);
          setPositionReady(true);
          setApiState("online");
        }
      } catch {
        // Newly activated objects can legitimately be waiting for propagation.
        if(!cancelled)setSingleContactFrame(null);
      } finally { inFlight = false; }
    };
    void refresh();
    const interval = window.setInterval(refresh, appSettings.orbit.position_update_ms);
    return () => { cancelled = true; window.clearInterval(interval); };
  }, [appSettings.orbit.position_update_ms, displayedSatelliteNoradId, settingsLoaded]);

  useEffect(() => {
    if (displayedGroupId === null) return;
    const groupId = displayedGroupId;
    return () => { void releaseSatelliteGroupDisplay(groupId).catch(() => undefined); };
  }, [displayedGroupId]);

  useEffect(() => {
    if (!settingsLoaded || displayedGroupId === null) return;
    let cancelled = false;
    let inFlight = false;
    const renew = async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        await requestSatelliteGroupDisplay(displayedGroupId, appSettings.group_orbit);
        if (!cancelled) setApiState("online");
      } catch {
        if (!cancelled) setApiState("offline");
      } finally { inFlight = false; }
    };
    void renew();
    const interval = window.setInterval(renew, appSettings.group_orbit.refresh_seconds * 1000);
    return () => { cancelled = true; window.clearInterval(interval); };
  }, [appSettings.group_orbit.prediction_hours, appSettings.group_orbit.refresh_seconds, appSettings.group_orbit.step_seconds, displayedGroupId, settingsLoaded]);

  useEffect(() => {
    if (!settingsLoaded || displayedGroupId === null) return;
    let cancelled = false;
    let inFlight = false;
    const refresh = async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        const positions = await getSatelliteGroupPositions(displayedGroupId, nowRef.current);
        if (!cancelled) {
          setGroupPositions(positions);
          const first=positions.find(p=>p.position&&p.satellite.norad_id&&p.state_time&&p.source);
          setGroupContactFrame(first?.state_time?{at:first.state_time,groupId:displayedGroupId,objects:positions.filter(p=>p.position&&p.satellite.norad_id&&p.state_time===first.state_time&&p.source).map(p=>({id:p.satellite.id,runId:p.source!.run_id,target:ecefTarget(p.position)}))}:null);
          setApiState("online");
        }
      } catch {
        if (!cancelled) {setGroupPositions([]);setGroupContactFrame(null);}
      } finally { inFlight = false; }
    };
    void refresh();
    const interval = window.setInterval(refresh, appSettings.group_orbit.position_update_ms);
    return () => { cancelled = true; window.clearInterval(interval); };
  }, [appSettings.group_orbit.position_update_ms, displayedGroupId, settingsLoaded]);

  useEffect(() => {
    if (!settingsLoaded || !pathActive || !displayedSatelliteNoradId) return;
    let cancelled = false;
    let inFlight = false;
    const refresh = async () => {
      if (inFlight) return;
      inFlight = true;
      const center = nowRef.current;
      const start = new Date(center.getTime() - appSettings.orbit.path.history_minutes * 60_000);
      const end = new Date(center.getTime() + appSettings.orbit.path.prediction_hours * 3_600_000);
      try {
        const result = await getSatelliteTrack(displayedSatelliteNoradId, start, end, appSettings.orbit.path.resolution_seconds, center);
        if (!cancelled) {
          setSatelliteTrack(result.points);
          setEffectivePathResolution(result.resolutionSeconds);
          setSatelliteIsMock(result.isMock);
          setApiState("online");
        }
      } catch {
        if (!cancelled) { setSatelliteTrack([]); setEffectivePathResolution(null); }
      } finally { inFlight = false; }
    };
    void refresh();
    const interval = window.setInterval(refresh, appSettings.orbit.path.refresh_seconds * 1000);
    return () => { cancelled = true; window.clearInterval(interval); };
  }, [appSettings.orbit.path.history_minutes, appSettings.orbit.path.prediction_hours, appSettings.orbit.path.refresh_seconds, appSettings.orbit.path.resolution_seconds, displayedSatelliteNoradId, pathActive, settingsLoaded]);

  const loadGroundStations=satelliteManagerOpen||(settingsOpen&&settingsTab==="ground")||appSettings.map.ground_stations_visible;
  useEffect(()=>{
    if(!settingsLoaded || !loadGroundStations) return;
    let cancelled=false;
    void listGroundStations().then(stations=>{
      if(!cancelled){setGroundStations(stations);setGroundStationsLoaded(true);setGroundStationsError(null);}
    }).catch(error=>{if(!cancelled)setGroundStationsError(error instanceof Error?error.message:String(error));});
    return ()=>{cancelled=true;};
  },[settingsLoaded,loadGroundStations,groundStationsRefresh]);

  const solarState = useMemo(() => getSolarState(now), [now]);
  const persistMapSettings = useCallback((patch: Partial<AppSettings["map"]>) => {
    updateSettings({...appSettings, map: {...appSettings.map, ...patch}});
  }, [appSettings, updateSettings]);
  const handleBasemapChange = useCallback((next: Basemap) => { setBasemap(next); persistMapSettings({basemap: next}); }, [persistMapSettings]);
  const handleEnvironmentChange = useCallback((enabled: boolean) => { setScene((current) => ({...current, spaceEnvironment: enabled})); persistMapSettings({space_environment: enabled}); }, [persistMapSettings]);
  const handleDebugChange = useCallback((debug: boolean) => { setScene((current) => ({...current, debug})); persistMapSettings({debug}); }, [persistMapSettings]);
  const handleShadowDebugChange = useCallback((next: ShadowDebugState) => { setShadowDebug((current) => current.ready === next.ready && current.triangleCount === next.triangleCount ? current : next); }, []);
  const handleOrbitDebugChange = useCallback((next: OrbitDebugState) => {
    setOrbitDebug((current) => current.ready === next.ready
      && current.shaderVariant === next.shaderVariant
      && current.historyVertices === next.historyVertices
      && current.predictionVertices === next.predictionVertices
      && current.headingVertices === next.headingVertices
      && current.error === next.error ? current : next);
  }, []);
  const handleShadowOpacityChange = useCallback((shadowOpacity: number) => { setScene((current) => ({...current, shadowOpacity})); persistMapSettings({shadow_opacity: shadowOpacity}); }, [persistMapSettings]);
  const handleThemeBaseColorChange = useCallback((themed_base_color: string) => { persistMapSettings({themed_base_color}); }, [persistMapSettings]);
  const handleThemeContrastChange = useCallback((themed_contrast: number) => { persistMapSettings({themed_contrast}); }, [persistMapSettings]);
  const handleTimeScaleChange = useCallback((scale: number) => { applyTimeScale(scale); persistMapSettings({time_scale: scale}); }, [applyTimeScale, persistMapSettings]);
  const handleTimeReset = useCallback(() => {
    const realTimestamp = Date.now();
    const scale = simulationClockRef.current.scale;
    simulationClockRef.current = {initialized: true, realAnchorMs: realTimestamp, simulationAnchorMs: realTimestamp, scale};
    const nextNow = new Date(realTimestamp);
    nowRef.current = nextNow;
    setNow(nextNow);
    setTimeResetKey((key) => key + 1);
  }, []);
  const handleRotationChange = useCallback((_active: boolean, reason: RotationReason) => { setRotationReason((current) => current === reason ? current : reason); }, []);
  const handleReset = useCallback(() => { setFollowSatellite(false); setResetKey((key) => key + 1); }, []);
  const handleMapSettingsReset = useCallback(() => {
    const defaults = DEFAULT_APP_SETTINGS.map;
    setBasemap(defaults.basemap);
    setScene({spaceEnvironment: defaults.space_environment, shadowOpacity: defaults.shadow_opacity, debug: defaults.debug});
    applyTimeScale(defaults.time_scale);
    handleTimeReset();
    updateSettings({...appSettings, map: {...defaults, ground_stations_visible:appSettings.map.ground_stations_visible,ground_station_hidden_marker_ids:appSettings.map.ground_station_hidden_marker_ids,ground_station_names_visible:appSettings.map.ground_station_names_visible,ground_station_cones_visible:appSettings.map.ground_station_cones_visible,ground_station_contacts_visible:appSettings.map.ground_station_contacts_visible,ground_station_hidden_cone_ids:appSettings.map.ground_station_hidden_cone_ids,ground_station_volume_opacity:appSettings.map.ground_station_volume_opacity,ground_station_render_extent_km:appSettings.map.ground_station_render_extent_km}});
  }, [appSettings, applyTimeScale, handleTimeReset, updateSettings]);
  const handleSingleOrbitSettingsChange = useCallback((next: OrbitDisplaySettings) => { updateSettings({...appSettings, orbit: next}); }, [appSettings, updateSettings]);
  const handleGroupOrbitSettingsChange = useCallback((next: GroupOrbitDisplaySettings) => { updateSettings({...appSettings, group_orbit: next}); }, [appSettings, updateSettings]);
  const handleOrbitSettingsReset = useCallback(() => {
    if (displayTarget.kind === "group") updateSettings({...appSettings, group_orbit: {...DEFAULT_APP_SETTINGS.group_orbit}});
    else updateSettings({...appSettings, orbit: {...DEFAULT_APP_SETTINGS.orbit, path: {...DEFAULT_APP_SETTINGS.orbit.path}}});
  }, [appSettings, displayTarget.kind, updateSettings]);
  const handleSatelliteSelect = useCallback(() => setFollowSatellite(true), []);
  const handleDisplayedSatelliteChange = useCallback((noradId: string) => {
    selectDisplayedSatellite(noradId);
    setObjectsOpen(true);
    setGroupsOpen(false);
    setDetailsOpen(true);
  }, [selectDisplayedSatellite]);
  const handleGroupDisplay = useCallback((groupId: number) => {
    lastGroupIdRef.current = groupId;
    setDisplayTarget({kind: "group", groupId});
    setFollowSatellite(false);
    setPositionReady(false);
    setPositionInterpolated(false);
    setSatelliteTrack([]);
    setEffectivePathResolution(null);
    setOrbitDebug(EMPTY_ORBIT_DEBUG);
    setGroupPositions([]);
    setGroupContactFrame(null);
    setSingleContactFrame(null);
    setObjectsOpen(false);
    setGroupsOpen(true);
    setDetailsOpen(true);
  }, []);
  const handleSingleMode = useCallback(() => {
    if (displayTarget.kind === "group") {
      selectDisplayedSatellite(selectedNoradRef.current);
      setObjectsOpen(true);
    } else setObjectsOpen((open) => !open);
    setGroupsOpen(false);
    setSatelliteManagerOpen(false);
    setSettingsOpen(false);
  }, [displayTarget.kind, selectDisplayedSatellite]);
  const handleGroupMode = useCallback(() => {
    if (displayTarget.kind === "satellite" && lastGroupIdRef.current !== null && satelliteGroups.some((group) => group.id === lastGroupIdRef.current)) {
      handleGroupDisplay(lastGroupIdRef.current);
    } else setGroupsOpen((open) => !open);
    setObjectsOpen(false);
    setSatelliteManagerOpen(false);
    setSettingsOpen(false);
  }, [displayTarget.kind, handleGroupDisplay, satelliteGroups]);

  const rotationLabel = followSatellite && displayTarget.kind === "satellite"
    ? "CAMERA LOCKED TO SATELLITE · EARTH ROTATING"
    : rotationReason === "zoom"
      ? "CAMERA LOCKED TO EARTH ROTATION"
      : `${timeScale}× EARTH ROTATION ACTIVE`;
  const cameraSunDelta = normalizeLongitude(orientation.longitude - solarState.longitude);
  const altitudeRatio = satellite.altitude / EARTH_RADIUS_KM;
  const mapProjection = mapSession?.map.getProjection().type ?? "--";
  const selectedPositionReady = displayTarget.kind === "satellite" && positionReady && satellite.norad === selectedNoradId;
  const visibleGroupPositions = displayTarget.kind === "group" ? groupPositions : [];
  const contactFrame=displayTarget.kind==="satellite"?(selectedPositionReady&&singleContactFrame?.noradId===displayedSatelliteNoradId?singleContactFrame:null):(visibleGroupPositions.length&&groupContactFrame?.groupId===displayedGroupId?groupContactFrame:null);
  const placement=contactPlacement(displayTarget.kind,appSettings.orbit.path.mode,appSettings.group_orbit.marker_placement);
  const contactDisplay=useLiveContacts(shownGroundStations,contactFrame,settingsLoaded&&appSettings.map.ground_stations_visible&&appSettings.map.ground_station_contacts_visible);
  const listPanelOpen = objectsOpen || groupsOpen;
  const closeWorkspacePanels = () => {
    setObjectsOpen(false); setGroupsOpen(false); setDetailsOpen(false);
    setSatelliteManagerOpen(false); setSettingsOpen(false);
  };
  const analysis = workspace === "analysis";

  return (
    <main className={`monitor-shell${analysis ? " analysis-shell" : ""}`} data-layer="page">
      <header className="topbar">
        <div className="brand"><span className="brand-mark"/><div><strong>WORLDSAT</strong><small>MISSION MONITOR</small></div></div>
        <nav className="workspace-navigation" aria-label="Workspace">
          <Link href="/" aria-current={!analysis ? "page" : undefined} onClick={analysis ? closeWorkspacePanels : undefined}>Globe</Link>
          <Link href="/analysis" aria-current={analysis ? "page" : undefined} onClick={!analysis ? closeWorkspacePanels : undefined}>Analysis</Link>
        </nav>
        <div className="topbar-actions">
          <div className="system-state"><span className={apiState === "online" ? "online" : ""}/> {displayTarget.kind === "group" ? "GROUP DISPLAY" : satelliteIsMock ? "MOCK DATA" : "PROPAGATED DATA"} <b>UTC {now === INITIAL_UTC ? "--:--:--" : now.toISOString().slice(11, 19)}</b></div>
          <div className="display-mode-switch" role="group" aria-label="Display mode">
            <button className={`settings-trigger mode-trigger ${displayTarget.kind === "satellite" && objectsOpen ? "active" : ""}`} onClick={handleSingleMode} aria-expanded={objectsOpen}><i/><span>SINGLE</span></button>
            <button className={`settings-trigger mode-trigger ${displayTarget.kind === "group" && groupsOpen ? "active" : ""}`} onClick={handleGroupMode} aria-expanded={groupsOpen}><i/><span>GROUP</span></button>
          </div>
          <button className={`settings-trigger ${detailsOpen ? "active" : ""}`} onClick={() => {setDetailsOpen((open) => !open);setSettingsOpen(false);setSatelliteManagerOpen(false);}} aria-expanded={detailsOpen} aria-label="Toggle display details"><i/><span>DETAILS</span></button>
          <button className={`settings-trigger ${satelliteManagerOpen ? "active" : ""}`} onClick={() => { setSatelliteManagerOpen((open) => !open); setObjectsOpen(false); setGroupsOpen(false); setDetailsOpen(false); setSettingsOpen(false); }} aria-expanded={satelliteManagerOpen} aria-label="Open object manager"><i/><span>MANAGER</span></button>
          <button className={`settings-trigger ${settingsOpen?"active":""}`} aria-expanded={settingsOpen} aria-label="Open settings" onClick={()=>{setSettingsOpen(open=>!open);setObjectsOpen(false);setGroupsOpen(false);setDetailsOpen(false);setSatelliteManagerOpen(false);}}><i/><span>SETTINGS</span></button>
        </div>
      </header>
      <section className={`viewport${analysis ? " analysis-viewport" : ""}`}>
        <div className="workspace-globe" data-layer="workspace-globe" ref={globeHostRef}>
        <SpaceBackground enabled={scene.spaceEnvironment} orientation={orientation} solarState={solarState}/>
        <GlobeMap workspace={workspace} settingsReady={settingsLoaded} basemap={basemap} followSatellite={displayTarget.kind === "satellite" && followSatellite && selectedPositionReady} resetKey={resetKey} satellite={satellite} themeBaseColor={appSettings.map.themed_base_color} themeContrast={appSettings.map.themed_contrast} timeResetKey={timeResetKey} timeScale={timeScale} onMapSession={setMapSession} onMapState={setMapState} onOrientationChange={setOrientation} onRotationChange={handleRotationChange}>
          <DayNightLayer enabled={scene.spaceEnvironment} mapSession={mapSession} onDebugState={handleShadowDebugChange} opacity={scene.shadowOpacity} solarState={solarState}/>
        </GlobeMap>
        <GroundStationConeLayer mapSession={mapSession} stations={coneStations} visible={placement==="orbit"&&appSettings.map.ground_stations_visible&&appSettings.map.ground_station_cones_visible} hiddenIds={appSettings.map.ground_station_hidden_cone_ids} opacity={appSettings.map.ground_station_volume_opacity} displayKm={appSettings.map.ground_station_render_extent_km}/>
        <GroundStationContactLayer mapSession={mapSession} lines={contactDisplay.lines} active={contactDisplay.active} placement={placement}/>
        <GroundStationLayer mapSession={mapSession} stations={shownGroundStations} visible={appSettings.map.ground_stations_visible} names={appSettings.map.ground_station_names_visible}/>
        <GroupSatelliteLayer mapSession={mapSession} positions={visibleGroupPositions} selectedNoradId="" settings={appSettings.group_orbit} onSelect={handleDisplayedSatelliteChange}/>
        {selectedPositionReady && <SatelliteLayer mapSession={mapSession} satellite={satellite} track={pathActive ? satelliteTrack : []} selected onSelect={handleSatelliteSelect} onDebugState={handleOrbitDebugChange}/>} 
        <div className="eyebrow">ORBITAL VIEW / EARTH DETAIL</div>
        <div className="coordinates">{formatCoordinate(orientation.latitude, "N", "S")}&nbsp;&nbsp; {formatCoordinate(orientation.longitude, "E", "W")}&nbsp;&nbsp; Z{orientation.zoom.toFixed(1)}</div>
        <div className="map-credit"><BasemapCredit basemap={basemap}/></div>
        {displayTarget.kind === "group"
          ? <div className="legend"><span><i className="sat-symbol"/> GROUP MEMBER</span><span>{appSettings.group_orbit.marker_placement.toUpperCase()}</span><span>{visibleGroupPositions.length}/{displayedGroup?.member_count ?? "--"} READY</span></div>
          : <div className="legend"><span><i className="sat-symbol"/> SATELLITE</span><span><i className="history-symbol"/> HISTORY</span><span><i className="prediction-symbol"/> PREDICTION</span><span><i className="vector-symbol"/> HEADING VECTOR</span></div>}
        <div className="controls"><span>{rotationLabel}</span><span>DRAG CHANGES CAMERA · EARTH KEEPS ROTATING</span><button onClick={handleReset} aria-label="Reset globe camera">RESET VIEW</button></div>
        </div>
        {analysis && <AnalysisWorkspace target={displayTarget.kind === "group" ? displayedGroup?.name ?? `Group ${displayedGroupId}` : satelliteIsMock ? "No propagated satellite selected" : satellite.name} mode={displayTarget.kind} utc={now === INITIAL_UTC ? null : now} stationCounts={groundStationsLoaded && !groundStationsError ? {managed: groundStations.length, enabled: groundStations.filter(station => station.enabled).length} : null} stationError={Boolean(groundStationsError)}/>}
        {scene.debug && <aside className="debug-overlay" data-layer="debug-overlay" aria-label="Scene debug telemetry"><strong>SCENE DEBUG</strong><dl><div><dt>SIM UTC</dt><dd>{now.toISOString()}</dd></div><div><dt>DISPLAY MODE</dt><dd>{displayTarget.kind.toUpperCase()}</dd></div><div><dt>TIME SCALE</dt><dd>{timeScale}×</dd></div><div><dt>EARTH ROT</dt><dd>{orientation.earthRotationDegrees.toFixed(3)}°</dd></div><div><dt>CAMERA FRAME</dt><dd>{orientation.cameraLockedToEarth ? "EARTH-LOCKED" : "INERTIAL"}</dd></div><div><dt>MAP PROJECTION</dt><dd>{mapProjection.toUpperCase()}</dd></div><div><dt>SUBSOLAR LON</dt><dd>{solarState.longitude.toFixed(3)}°</dd></div><div><dt>SUN RA (ECI)</dt><dd>{solarState.rightAscension.toFixed(3)}°</dd></div><div><dt>CAMERA / SUN Δ</dt><dd>{cameraSunDelta.toFixed(3)}°</dd></div><div><dt>SHADOW RENDER</dt><dd className={shadowDebug.ready ? "ok" : "bad"}>{shadowDebug.ready ? "READY" : "MISSING"}</dd></div><div><dt>SHADOW MESH</dt><dd>{shadowDebug.triangleCount} TRIANGLES</dd></div><div><dt>ORBIT RENDER</dt><dd className={displayTarget.kind === "group" || orbitDebug.ready ? "ok" : "bad"}>{displayTarget.kind === "group" ? `GROUP ${appSettings.group_orbit.marker_placement.toUpperCase()}` : orbitDebug.ready ? "READY" : "MISSING"}</dd></div><div><dt>ORBIT SHADER</dt><dd>{displayTarget.kind === "group" ? "N/A" : orbitDebug.shaderVariant.toUpperCase()}</dd></div><div><dt>ORBIT VERTICES</dt><dd>{displayTarget.kind === "group" ? "N/A" : `${orbitDebug.historyVertices} H · ${orbitDebug.predictionVertices} P · ${orbitDebug.headingVertices} V`}</dd></div><div><dt>ORBIT ERROR</dt><dd className={orbitDebug.error ? "bad" : ""}>{displayTarget.kind === "group" ? "--" : orbitDebug.error ?? "--"}</dd></div><div><dt>SAT ALTITUDE</dt><dd>{displayTarget.kind === "group" ? "--" : `${satellite.altitude.toFixed(1)} km · ${(altitudeRatio * 100).toFixed(2)}% R⊕`}</dd></div><div><dt>GROUP MARKERS</dt><dd>{visibleGroupPositions.length}</dd></div><div><dt>PATH POINTS</dt><dd>{pathActive ? satelliteTrack.length : 0}</dd></div><div><dt>PATH STEP</dt><dd>{pathActive && effectivePathResolution ? `${effectivePathResolution} s` : "--"}</dd></div></dl></aside>}
        {settingsOpen&&<SettingsPanel tab={settingsTab} onTab={setSettingsTab} onClose={()=>setSettingsOpen(false)}>
          {settingsTab==="map"?<MapSettingsPanel basemap={basemap} scene={scene} themeBaseColor={appSettings.map.themed_base_color} themeContrast={appSettings.map.themed_contrast} timeScale={timeScale} onBasemapChange={handleBasemapChange} onDebugChange={handleDebugChange} onEnvironmentChange={handleEnvironmentChange} onShadowOpacityChange={handleShadowOpacityChange} onThemeBaseColorChange={handleThemeBaseColorChange} onThemeContrastChange={handleThemeContrastChange} onTimeReset={handleTimeReset} onTimeScaleChange={handleTimeScaleChange} onReset={handleMapSettingsReset}/>:settingsTab==="orbital"?<OrbitSettingsPanel displayMode={displayTarget.kind} singleSettings={appSettings.orbit} groupSettings={appSettings.group_orbit} effectivePathResolution={displayTarget.kind === "satellite" && pathActive ? effectivePathResolution : null} onSingleChange={handleSingleOrbitSettingsChange} onGroupChange={handleGroupOrbitSettingsChange} onReset={handleOrbitSettingsReset}/>:<GroundStationSettings visible={appSettings.map.ground_stations_visible} names={appSettings.map.ground_station_names_visible} cones={appSettings.map.ground_station_cones_visible} nadir={placement==="nadir"} contacts={appSettings.map.ground_station_contacts_visible} contactMessage={contactDisplay.message} onContacts={value=>persistMapSettings({ground_station_contacts_visible:value})} opacity={appSettings.map.ground_station_volume_opacity} displayKm={appSettings.map.ground_station_render_extent_km} onDisplayKm={value=>persistMapSettings({ground_station_render_extent_km:value})} onVisibility={value=>persistMapSettings({ground_stations_visible:value})} onNames={value=>persistMapSettings({ground_station_names_visible:value})} onCones={value=>persistMapSettings({ground_station_cones_visible:value})} onOpacity={value=>persistMapSettings({ground_station_volume_opacity:value})} onReset={()=>persistMapSettings({ground_stations_visible:false,ground_station_hidden_marker_ids:[],ground_station_names_visible:true,ground_station_cones_visible:false,ground_station_contacts_visible:false,ground_station_hidden_cone_ids:[],ground_station_volume_opacity:1,ground_station_render_extent_km:5000})}/>}
        </SettingsPanel>}
        {satelliteManagerOpen&&<SatelliteManager groups={satelliteGroups} onClose={()=>setSatelliteManagerOpen(false)} onChanged={refreshCatalogState} groundStations={<GroundStationPanel stations={groundStations} hiddenVolumeIds={appSettings.map.ground_station_hidden_cone_ids} onHiddenVolumeIds={value=>persistMapSettings({ground_station_hidden_cone_ids:value})} onElevationPreview={setElevationPreview} loaded={groundStationsLoaded} loadError={groundStationsError} onSaved={station=>setGroundStations(current=>[...current.filter(s=>s.id!==station.id),station].sort((a,b)=>a.name.localeCompare(b.name)))} onBulkEnabled={(ids,enabled)=>{const changed=new Set(ids);setGroundStations(current=>current.map(station=>changed.has(station.id)?{...station,enabled}:station));}} onDeleted={id=>{setGroundStations(current=>current.filter(s=>s.id!==id));persistMapSettings({ground_station_hidden_marker_ids:appSettings.map.ground_station_hidden_marker_ids.filter(value=>value!==id),ground_station_hidden_cone_ids:appSettings.map.ground_station_hidden_cone_ids.filter(value=>value!==id)});}} onRefresh={()=>setGroundStationsRefresh(n=>n+1)}/>}/>}

        {groupsOpen && <GroupPanel groups={satelliteGroups} displayedGroupId={displayedGroupId} onDisplayGroup={handleGroupDisplay} onClose={() => setGroupsOpen(false)}/>} 
        {objectsOpen && <SatellitePanel satellite={satellite} managedSatellites={managedSatellites} selectedNoradId={selectedNoradId} onSelect={handleDisplayedSatelliteChange}/>} 
        {detailsOpen && <DetailsPanel basemap={basemap} followSatellite={displayTarget.kind === "satellite" && followSatellite} satellite={satellite} satelliteId={displayedManagedSatellite?.id ?? null} group={displayedGroup} groupPositions={visibleGroupPositions} displayMode={displayTarget.kind} positionReady={selectedPositionReady} solarState={solarState} isMock={satelliteIsMock} interpolated={positionInterpolated} docked={listPanelOpen} onToggleFollow={() => setFollowSatellite((active) => !active)} onClose={() => setDetailsOpen(false)}/>} 
      </section>
      <footer>
        <span>{displayTarget.kind === "group" ? `GROUP ${displayedGroup?.name ?? displayedGroupId}` : `OBJECT ${satellite.name}`} DISPLAYED</span>
        <span>{activeDisplaySatellites.length || 1} MONITORED</span>
        {displayTarget.kind === "group" && <span>{visibleGroupPositions.length}/{displayedGroup?.member_count ?? "--"} POSITIONS READY</span>}
        <span>MAP <b className={mapState === "ready" ? "online" : ""}>{mapState.toUpperCase()}</b></span><span>ENVIRONMENT <b className={scene.spaceEnvironment ? "online" : ""}>{scene.spaceEnvironment ? `${timeScale}× UTC` : "OFF"}</b></span><span>API <b className={apiState === "online" ? "online" : ""}>{apiState.toUpperCase()}</b></span><span>SETTINGS <b className={persistenceState === "saved" ? "online" : ""}>{persistenceState.toUpperCase()}</b></span><em>UI CHECKPOINT 1.0</em>
      </footer>
    </main>
  );
}
