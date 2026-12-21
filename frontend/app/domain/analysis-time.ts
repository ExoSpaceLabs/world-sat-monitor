/** Session-local time controls. The backend remains the owner of orbital products. */
export type SimulationClock = {initialized: boolean; realAnchorMs: number; simulationAnchorMs: number; scale: number};
export const MINUTE_MS = 60_000;
export const ANALYSIS_WINDOW_HOURS = [1, 6, 24] as const;
export type AnalysisWindowHours = typeof ANALYSIS_WINDOW_HOURS[number];
export const DEFAULT_ANALYSIS_WINDOW_HOURS: AnalysisWindowHours = 6;

export function simulationTimeAt(clock: SimulationClock, realMs: number) {
  return clock.initialized ? clock.simulationAnchorMs + (realMs - clock.realAnchorMs) * clock.scale : realMs;
}

export function anchorSimulationClock(realMs: number, simulationMs: number, scale: number): SimulationClock {
  return {initialized: true, realAnchorMs: realMs, simulationAnchorMs: simulationMs, scale: Math.max(0, scale)};
}

export function simulationRotationDelta(previousMs: number, nextMs: number, rotationDegreesPerSecond: number) {
  return (nextMs - previousMs) / 1000 * rotationDegreesPerSecond;
}

export function analysisWindow(centerMs: number, hours: AnalysisWindowHours) {
  const center = Math.floor(centerMs / MINUTE_MS) * MINUTE_MS;
  const minutes = hours * 60;
  const startMs = center - minutes * MINUTE_MS / 2;
  return {startMs, endMs: startMs + minutes * MINUTE_MS, minutes};
}

export function cursorMinute(startMs: number, minutes: number, cursorMs: number) {
  return Math.max(0, Math.min(minutes, Math.round((cursorMs - startMs) / MINUTE_MS)));
}

export function cursorTime(startMs: number, minutes: number, offset: number) {
  return startMs + Math.max(0, Math.min(minutes, Math.round(offset))) * MINUTE_MS;
}

export function matchesCursorTime(at: string | null, cursorMs: number) {
  return at !== null && Date.parse(at) === cursorMs;
}

/** Move the visible interval and simulation cursor together, keeping their offset. */
export function shiftAnalysisCursor(centerMs: number | null, hours: AnalysisWindowHours, cursorMs: number, direction: number) {
  const window = analysisWindow(centerMs ?? cursorMs, hours);
  const center = cursorMs < window.startMs || cursorMs > window.endMs ? cursorMs : (centerMs ?? cursorMs);
  const delta = Math.sign(direction) * hours * 3_600_000;
  return {centerMs: center + delta, cursorMs: cursorMs + delta};
}
