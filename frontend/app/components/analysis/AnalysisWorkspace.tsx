import {ANALYSIS_WINDOW_HOURS, analysisWindow, cursorMinute, cursorTime, type AnalysisWindowHours} from "../../domain/analysis-time";

type AnalysisProps = {
  target: string;
  mode: "satellite" | "group";
  utc: Date | null;
  timeScale: number;
  windowCenterMs: number | null;
  windowHours: AnalysisWindowHours;
  onWindowHours: (hours: AnalysisWindowHours) => void;
  onCenterWindow: () => void;
  onShiftWindow: (direction: number) => void;
  onSeek: (timestamp: number) => void;
  onPause: () => void;
  onResume: () => void;
  onCurrentUtc: () => void;
  snapshotStatus: "loading" | "ready" | "unavailable";
  snapshotAt: string | null;
  synthetic: boolean;
  groupCoverage: {ready:number;total:number|null} | null;
  miniatureCollapsed: boolean;
  miniatureSize: number;
  onToggleMiniature: () => void;
  onMiniatureSize: (size: number) => void;
  stationCounts: {managed: number; enabled: number} | null;
  stationError: boolean;
};

function utcLabel(timestamp: number) {
  return new Date(timestamp).toISOString().slice(0, 16).replace("T", " ") + " UTC";
}

// The timeline is a cursor over the shared simulation clock, not a predictor.
export function AnalysisWorkspace({
  target, mode, utc, timeScale, windowCenterMs, windowHours, onWindowHours,
  onCenterWindow, onShiftWindow, onSeek, onPause, onResume, onCurrentUtc,
  snapshotStatus, snapshotAt, synthetic, groupCoverage,
  miniatureCollapsed, miniatureSize, onToggleMiniature, onMiniatureSize,
  stationCounts, stationError,
}: AnalysisProps) {
  const window = windowCenterMs === null ? null : analysisWindow(windowCenterMs, windowHours);
  const cursorMs = utc?.getTime() ?? null;
  const paused = timeScale === 0;
  const outsideWindow = window && cursorMs !== null && (cursorMs < window.startMs || cursorMs > window.endMs);
  const offset = window && cursorMs !== null ? cursorMinute(window.startMs, window.minutes, cursorMs) : 0;
  const positionStatus = snapshotStatus === "loading" ? "Loading orbital positions…"
    : snapshotStatus === "unavailable" ? "Orbital positions unavailable at cursor"
    : groupCoverage ? `${groupCoverage.ready}/${groupCoverage.total ?? "?"} positions available`
    : synthetic ? "Synthetic orbital position available" : "Propagated orbital position available";

  return (
    <>
      <section className="analysis-context" aria-label="Analysis context">
        <h1>Analysis</h1>
        <dl className="analysis-summary">
          <div><dt>{mode === "group" ? "Selected group" : "Selected satellite"}</dt><dd>{target}</dd></div>
          <div><dt>Simulation UTC</dt><dd>{utc ? utc.toISOString().slice(0, 19).replace("T", " ") : "Synchronizing…"}</dd></div>
          <div><dt>Managed stations</dt><dd>{stationCounts?.managed ?? (stationError ? "Unavailable" : "Loading…")}</dd></div>
          <div><dt>Enabled stations</dt><dd>{stationCounts?.enabled ?? (stationError ? "Unavailable" : "Loading…")}</dd></div>
          <div><dt>Orbit snapshot</dt><dd aria-label="Orbital snapshot status">{positionStatus}</dd>
            {snapshotStatus === "ready" && snapshotAt && <small className="analysis-muted">State UTC {snapshotAt}</small>}</div>
        </dl>
        <div className="analysis-miniature-controls">
          <button type="button" className="analysis-action" aria-expanded={!miniatureCollapsed} onClick={onToggleMiniature}>{miniatureCollapsed ? "Show globe" : "Hide globe"}</button>
          <label>Miniature size <input type="range" min="25" max="45" step="5" aria-label="Miniature size" value={miniatureSize} disabled={miniatureCollapsed} onChange={event=>onMiniatureSize(Number(event.target.value))}/></label>
        </div>
      </section>
      <section className="analysis-main" aria-label="Orbital analysis">
        <h2>Contact timeline</h2>
        <section className="analysis-clock" aria-label="Timeline time controls">
          <div className="analysis-clock-head">
            <div>
              <span className="analysis-muted">TIME CURSOR · {paused ? "PAUSED" : `RUNNING ${timeScale}×`}</span>
              <output aria-label="Timeline cursor UTC" className="analysis-cursor-utc">{utc ? utc.toISOString() : "Synchronizing…"}</output>
            </div>
            <div className="analysis-clock-actions">
              <button type="button" className="analysis-action" disabled={!utc} onClick={paused ? onResume : onPause}>{paused ? "Resume simulation" : "Pause simulation"}</button>
              <button type="button" className="analysis-action" disabled={!utc} onClick={onCurrentUtc}>Current UTC</button>
            </div>
          </div>
          <div className="analysis-window-actions">
            <button type="button" className="analysis-action" disabled={!window || !utc} onClick={()=>onShiftWindow(-1)}>Previous window</button>
            <label>Window <select aria-label="Timeline window" value={windowHours} onChange={event=>onWindowHours(Number(event.target.value) as AnalysisWindowHours)}>{ANALYSIS_WINDOW_HOURS.map(hours=><option key={hours} value={hours}>{hours} h</option>)}</select></label>
            <button type="button" className="analysis-action" disabled={!window || !utc} onClick={()=>onShiftWindow(1)}>Next window</button>
            <button type="button" className="analysis-action" disabled={!utc} onClick={onCenterWindow}>Center on cursor</button>
          </div>
          <input type="range" aria-label="Timeline UTC cursor" min={0} max={window?.minutes ?? 1} step={1} value={offset}
            disabled={!window || !utc}
            aria-valuetext={window ? utcLabel(cursorTime(window.startMs,window.minutes,offset)) : undefined}
            onChange={event=>{if(window)onSeek(cursorTime(window.startMs,window.minutes,Number(event.target.value)));}}/>
          <div className="analysis-window-labels"><time>{window ? utcLabel(window.startMs) : "—"}</time><time>{window ? utcLabel(window.endMs) : "—"}</time></div>
          {outsideWindow && <p className="analysis-muted">Cursor is outside this window. Center on cursor or select a time within the window.</p>}
        </section>
        <div className="analysis-empty">
          <p>Contact prediction data is not connected yet.</p>
          <p>Pass intervals and contact statistics will appear here once the prediction service is qualified.</p>
        </div>
      </section>
    </>
  );
}
