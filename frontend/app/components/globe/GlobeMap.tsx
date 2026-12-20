"use client";

import {useEffect, useRef} from "react";
import type {ReactNode} from "react";
import type {Map as MapLibreMap} from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import maplibreWorkerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import {
  INITIAL_VIEW,
  analysisViewportZoom,
  ROTATION_DEGREES_PER_SECOND,
  inertialCameraLongitude,
  shouldAutoRotate,
  shouldLockCameraToEarth,
  type SceneOrientation,
} from "../../domain/scene";
import type {Basemap, MapSession, MapState} from "../../domain/types";
import type {Satellite} from "../../domain/satellite";
import {
  THEMED_BASE_LAYER_ID,
  THEMED_SURFACE_LAYER_ID,
  fallbackStyle,
  loadBasemapStyle,
} from "../../maps/styles";

type RotationReason = "active" | "follow" | "zoom";

type GlobeMapProps = {
  workspace: "globe" | "analysis";
  basemap: Basemap;
  settingsReady: boolean;
  children?: ReactNode;
  followSatellite: boolean;
  resetKey: number;
  satellite: Satellite;
  themeBaseColor: string;
  themeContrast: number;
  timeResetKey: number;
  timeScale: number;
  onMapSession: (session: MapSession | null) => void;
  onMapState: (state: MapState) => void;
  onOrientationChange: (orientation: SceneOrientation) => void;
  onRotationChange: (active: boolean, reason: RotationReason) => void;
};

const ORIENTATION_REPORT_INTERVAL_MS = 33;
const WHEEL_INTERACTION_RELEASE_MS = 120;

function makeOrientation(
  map: MapLibreMap,
  earthRotationDegrees: number,
  cameraLockedToEarth: boolean,
): SceneOrientation {
  const center = map.getCenter();
  return {
    longitude: center.lng,
    inertialLongitude: inertialCameraLongitude(center.lng, earthRotationDegrees),
    earthRotationDegrees,
    cameraLockedToEarth,
    latitude: center.lat,
    zoom: map.getZoom(),
    bearing: map.getBearing(),
    pitch: map.getPitch(),
  };
}

function makeAtmosphereTransparent(map: MapLibreMap) {
  map.setProjection({type: "globe"});
  map.setSky({
    "sky-color": "rgba(0, 0, 0, 0)",
    "horizon-color": "rgba(0, 0, 0, 0)",
    "fog-color": "rgba(0, 0, 0, 0)",
    "fog-ground-blend": 0,
    "horizon-fog-blend": 0,
    "sky-horizon-blend": 0,
    "atmosphere-blend": 0,
  });
}

export function GlobeMap({
  workspace,
  basemap,
  settingsReady,
  children,
  followSatellite,
  resetKey,
  satellite,
  themeBaseColor,
  themeContrast,
  timeResetKey,
  timeScale,
  onMapSession,
  onMapState,
  onOrientationChange,
  onRotationChange,
}: GlobeMapProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const maplibreRef = useRef<MapSession["maplibre"] | null>(null);
  const styleRequestRef = useRef(0);
  const styleRevisionRef = useRef(0);
  const basemapRef = useRef(basemap);
  const themeBaseColorRef = useRef(themeBaseColor);
  const themeContrastRef = useRef(themeContrast);
  const fallbackActiveRef = useRef(false);
  const styleTransitionRef = useRef(true);
  const followRef = useRef(followSatellite);
  const workspaceRef = useRef(workspace);
  const timeScaleRef = useRef(timeScale);
  const earthRotationRef = useRef(0);
  const appliedMapRotationRef = useRef(0);
  const pendingMapRotationRef = useRef(0);
  const callbacksRef = useRef({onMapSession, onMapState, onOrientationChange, onRotationChange});

  useEffect(() => { followRef.current = followSatellite; }, [followSatellite]);
  useEffect(() => { workspaceRef.current = workspace; }, [workspace]);
  useEffect(() => { timeScaleRef.current = timeScale; }, [timeScale]);
  useEffect(() => {
    callbacksRef.current = {onMapSession, onMapState, onOrientationChange, onRotationChange};
  }, [onMapSession, onMapState, onOrientationChange, onRotationChange]);

  // Keep the SSR globe shell mounted. Capture hydrated preferences before
  // the construction effect runs, including settings arriving during import.
  useEffect(() => {
    if (!mapRef.current) {
      basemapRef.current = basemap;
      themeBaseColorRef.current = themeBaseColor;
      themeContrastRef.current = themeContrast;
    }
  }, [basemap, themeBaseColor, themeContrast, settingsReady]);

  useEffect(() => {
    if (!settingsReady) return;
    let disposed = false;
    let map: MapLibreMap | null = null;
    let animationFrame = 0;
    let lastFrame = performance.now();
    let lastOrientationReport = 0;
    let cameraLockedToEarth = false;
    let lastRotationReason: RotationReason | null = null;
    let userInteracting = false;
    let wheelReleaseTimer = 0;
    let cleanupInteraction: (() => void) | null = null;

    const reportOrientation = (force = false) => {
      if (!map) return;
      const timestamp = performance.now();
      if (!force && timestamp - lastOrientationReport < ORIENTATION_REPORT_INTERVAL_MS) return;
      lastOrientationReport = timestamp;
      callbacksRef.current.onOrientationChange(
        makeOrientation(map, earthRotationRef.current, cameraLockedToEarth),
      );
    };

    const initialBasemap = basemapRef.current;
    const initialBaseColor = themeBaseColorRef.current;
    const initialContrast = themeContrastRef.current;
    void Promise.all([
      import("maplibre-gl"),
      loadBasemapStyle(initialBasemap, {
        baseColor: themeBaseColorRef.current,
        contrast: themeContrastRef.current,
      }).catch(() => {
        fallbackActiveRef.current = true;
        return fallbackStyle();
      }),
    ]).then(([maplibre, style]) => {
      if (disposed || !containerRef.current) return;
      // MapLibre v6 requires bundler consumers to provide a worker URL. Keep it
      // configured because the satellite basemap still uses vector sources.
      maplibre.setWorkerUrl(maplibreWorkerUrl);
      maplibreRef.current = maplibre;
      map = new maplibre.Map({
        container: containerRef.current,
        center: INITIAL_VIEW.center,
        zoom: INITIAL_VIEW.zoom,
        bearing: INITIAL_VIEW.bearing,
        pitch: INITIAL_VIEW.pitch,
        minZoom: 0,
        maxZoom: 18,
        attributionControl: false,
        renderWorldCopies: false,
        canvasContextAttributes: {alpha: true},
        style,
      });
      mapRef.current = map;

      map.on("style.load", () => {
        if (!map || !maplibreRef.current) return;
        makeAtmosphereTransparent(map);
        // Report the installed source, not the requested settings value.
        const actualBasemap = map.getSource("osm-standard") ? "street"
          : map.getSource("satellite-imagery") ? "satellite"
          : map.getSource("esri-dark-base") ? "dark"
          : map.getSource("osm-fallback") ? "fallback" : "unknown";
        if (containerRef.current) containerRef.current.dataset.activeBasemap = actualBasemap;
        styleTransitionRef.current = false;
        styleRevisionRef.current += 1;
        callbacksRef.current.onMapSession({
          map,
          maplibre: maplibreRef.current,
          styleRevision: styleRevisionRef.current,
        });
        callbacksRef.current.onMapState(fallbackActiveRef.current ? "fallback" : "ready");
      });
      map.on("error", () => {
        callbacksRef.current.onMapState("fallback");
        if (!map || fallbackActiveRef.current || basemapRef.current !== "dark") return;
        fallbackActiveRef.current = true;
        styleTransitionRef.current = true;
        callbacksRef.current.onMapSession(null);
        map.setStyle(fallbackStyle(), {diff: false});
      });
      map.on("webglcontextlost", () => {
        styleTransitionRef.current = true;
        callbacksRef.current.onMapSession(null);
        callbacksRef.current.onMapState("fallback");
      });
      map.on("move", () => reportOrientation());
      map.once("load", () => reportOrientation(true));
      // Settings may arrive while the dynamic import or initial style is loading.
      // Reconcile the latest requested style instead of leaving startup on a stale map.
      if (initialBasemap !== basemapRef.current || initialBaseColor !== themeBaseColorRef.current || initialContrast !== themeContrastRef.current) {
        const requestId = ++styleRequestRef.current;
        const desired = basemapRef.current;
        fallbackActiveRef.current = false;
        void loadBasemapStyle(desired, {baseColor: themeBaseColorRef.current, contrast: themeContrastRef.current})
          .then(next => {
            if (!disposed && requestId === styleRequestRef.current && mapRef.current) {
              styleTransitionRef.current = true;
              callbacksRef.current.onMapSession(null);
              callbacksRef.current.onMapState("loading");
              mapRef.current.setStyle(next, {diff: false});
            }
          }).catch(() => {
            if (!disposed && requestId === styleRequestRef.current && mapRef.current) {
              fallbackActiveRef.current = true;
              styleTransitionRef.current = true;
              callbacksRef.current.onMapSession(null);
              mapRef.current.setStyle(fallbackStyle(), {diff: false});
            }
          });
      }

      const canvas = map.getCanvasContainer();
      const beginPointerInteraction = () => {
        userInteracting = true;
      };
      const endPointerInteraction = () => {
        userInteracting = false;
      };
      const beginWheelInteraction = () => {
        userInteracting = true;
        window.clearTimeout(wheelReleaseTimer);
        wheelReleaseTimer = window.setTimeout(() => {
          userInteracting = false;
        }, WHEEL_INTERACTION_RELEASE_MS);
      };
      canvas.addEventListener("pointerdown", beginPointerInteraction);
      canvas.addEventListener("wheel", beginWheelInteraction, {passive: true});
      window.addEventListener("pointerup", endPointerInteraction);
      window.addEventListener("pointercancel", endPointerInteraction);
      cleanupInteraction = () => {
        canvas.removeEventListener("pointerdown", beginPointerInteraction);
        canvas.removeEventListener("wheel", beginWheelInteraction);
        window.removeEventListener("pointerup", endPointerInteraction);
        window.removeEventListener("pointercancel", endPointerInteraction);
        window.clearTimeout(wheelReleaseTimer);
      };

      const rotate = (timestamp: number) => {
        if (!map || disposed) return;
        const elapsedSeconds = Math.min((timestamp - lastFrame) / 1000, 0.1);
        lastFrame = timestamp;
        cameraLockedToEarth = shouldLockCameraToEarth({
          followSatellite: followRef.current,
          zoom: map.getZoom(),
        });
        const earthMovesUnderCamera = shouldAutoRotate({
          followSatellite: followRef.current,
          zoom: map.getZoom(),
        });
        const reason: RotationReason = followRef.current
          ? "follow"
          : cameraLockedToEarth
            ? "zoom"
            : "active";

        if (reason !== lastRotationReason) {
          lastRotationReason = reason;
          callbacksRef.current.onRotationChange(true, reason);
        }

        const rotationDelta = ROTATION_DEGREES_PER_SECOND
          * elapsedSeconds
          * Math.max(0, timeScaleRef.current);
        earthRotationRef.current += rotationDelta;

        if (!styleTransitionRef.current && earthMovesUnderCamera && rotationDelta !== 0) {
          if (userInteracting || map.isMoving()) {
            pendingMapRotationRef.current += rotationDelta;
          } else {
            const visualRotation = rotationDelta + pendingMapRotationRef.current;
            pendingMapRotationRef.current = 0;
            const center = map.getCenter();
            map.jumpTo({center: [center.lng - visualRotation, center.lat]});
            appliedMapRotationRef.current += visualRotation;
          }
        } else {
          pendingMapRotationRef.current = 0;
        }

        reportOrientation();
        animationFrame = requestAnimationFrame(rotate);
      };
      animationFrame = requestAnimationFrame(rotate);
    });

    return () => {
      disposed = true;
      styleRequestRef.current += 1;
      styleTransitionRef.current = true;
      cancelAnimationFrame(animationFrame);
      cleanupInteraction?.();
      callbacksRef.current.onMapSession(null);
      map?.remove();
      mapRef.current = null;
      maplibreRef.current = null;
    };
  }, [settingsReady]);

  useEffect(() => {
    const map = mapRef.current;
    const basemapChanged = basemapRef.current !== basemap;
    const baseColorChanged = themeBaseColorRef.current !== themeBaseColor;
    const contrastChanged = themeContrastRef.current !== themeContrast;
    const themeChanged = basemap === "dark" && (baseColorChanged || contrastChanged);
    if (!map) {
      basemapRef.current = basemap;
      themeBaseColorRef.current = themeBaseColor;
      themeContrastRef.current = themeContrast;
      return;
    }
    if (!basemapChanged && !themeChanged) return;

    if (!basemapChanged && themeChanged) {
      const surfaceLayerReady = Boolean(map.getLayer(THEMED_SURFACE_LAYER_ID));
      const baseLayerReady = Boolean(map.getLayer(THEMED_BASE_LAYER_ID));
      if (surfaceLayerReady && baseLayerReady) {
        if (baseColorChanged) {
          map.setPaintProperty(THEMED_SURFACE_LAYER_ID, "background-color", themeBaseColor);
        }
        if (contrastChanged) {
          map.setPaintProperty(THEMED_BASE_LAYER_ID, "raster-contrast", themeContrast);
        }
        themeBaseColorRef.current = themeBaseColor;
        themeContrastRef.current = themeContrast;
        map.triggerRepaint();
        return;
      }
    }

    basemapRef.current = basemap;
    themeBaseColorRef.current = themeBaseColor;
    themeContrastRef.current = themeContrast;
    fallbackActiveRef.current = false;
    const requestId = ++styleRequestRef.current;
    styleTransitionRef.current = true;
    if (containerRef.current) containerRef.current.dataset.activeBasemap = "loading";
    callbacksRef.current.onMapSession(null);
    onMapState("loading");
    void loadBasemapStyle(basemap, {baseColor: themeBaseColor, contrast: themeContrast})
      .then((style) => {
        if (requestId === styleRequestRef.current && mapRef.current) mapRef.current.setStyle(style, {diff: false});
      })
      .catch(() => {
        if (requestId === styleRequestRef.current && mapRef.current) {
          fallbackActiveRef.current = true;
          mapRef.current.setStyle(fallbackStyle(), {diff: false});
          onMapState("fallback");
        }
      });
  }, [basemap, onMapState, themeBaseColor, themeContrast]);

  useEffect(() => {
    if (!followSatellite) return;
    const map = mapRef.current;
    map?.easeTo({
      center: [satellite.lon, satellite.lat],
      zoom: workspace === "analysis" ? map.getZoom() : Math.max(map.getZoom(), 2.4),
      duration: 900,
    });
  }, [followSatellite, satellite.lat, satellite.lon, workspace]);

  useEffect(() => {
    if (resetKey === 0) return;
    const map = mapRef.current;
    if (!map) return;
    const {clientWidth, clientHeight} = map.getContainer();
    const zoom = workspaceRef.current === "analysis" ? analysisViewportZoom(clientWidth, clientHeight) : INITIAL_VIEW.zoom;
    map.easeTo({...INITIAL_VIEW, zoom, duration: 850});
    // Workspace changes are managed by the host resize effect; only Reset
    // should restore INITIAL_VIEW.center rather than the shared current centre.
  }, [resetKey]);

  useEffect(() => {
    if (timeResetKey === 0) return;
    const map = mapRef.current;
    if (map && appliedMapRotationRef.current !== 0) {
      const center = map.getCenter();
      map.jumpTo({
        center: [center.lng + appliedMapRotationRef.current, center.lat],
      });
    }
    earthRotationRef.current = 0;
    appliedMapRotationRef.current = 0;
    pendingMapRotationRef.current = 0;
    if (map) {
      const locked = shouldLockCameraToEarth({followSatellite: followRef.current, zoom: map.getZoom()});
      callbacksRef.current.onOrientationChange(makeOrientation(map, 0, locked));
    }
  }, [timeResetKey]);

  return (
    <div
      className="globe-map"
      aria-label="Interactive rotating 3D Earth map"
      data-layer="globe-map"
    >
      <div ref={containerRef} className="globe-map-host" data-active-basemap="loading"/>
      {children}
    </div>
  );
}
