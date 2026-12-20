type AnalysisProps = {
  target: string;
  mode: "satellite" | "group";
  utc: Date | null;
  stationCounts: {managed: number; enabled: number} | null;
  stationError: boolean;
};

// The workspace consumes the same display context as the globe. This is not
// a contact predictor: no timeline or contact statistics are fabricated.
export function AnalysisWorkspace({target, mode, utc, stationCounts, stationError}: AnalysisProps) {
  return (
    <>
      <section className="analysis-context" aria-label="Analysis context">
        <h1>Analysis</h1>
        <dl className="analysis-summary">
          <div><dt>{mode === "group" ? "Selected group" : "Selected satellite"}</dt><dd>{target}</dd></div>
          <div><dt>Simulation UTC</dt><dd>{utc ? utc.toISOString().slice(0, 19).replace("T", " ") : "Synchronizing…"}</dd></div>
          <div><dt>Managed stations</dt><dd>{stationCounts?.managed ?? (stationError ? "Unavailable" : "Loading…")}</dd></div>
          <div><dt>Enabled stations</dt><dd>{stationCounts?.enabled ?? (stationError ? "Unavailable" : "Loading…")}</dd></div>
        </dl>
      </section>
      <section className="analysis-main" aria-label="Orbital analysis">
        <h2>Contact timeline</h2>
        <div className="analysis-empty">
          <p>Contact prediction data is not connected yet.</p>
          <p>Pass intervals and contact statistics will appear here once the prediction service is qualified.</p>
        </div>
      </section>
    </>
  );
}
