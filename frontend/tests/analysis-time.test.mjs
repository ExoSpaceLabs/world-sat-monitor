import assert from "node:assert/strict";
import test from "node:test";
import {
  anchorSimulationClock, simulationTimeAt, simulationRotationDelta,
  analysisWindow, cursorMinute, cursorTime, matchesCursorTime, shiftAnalysisCursor,
} from "../app/domain/analysis-time.ts";

test("one anchored simulation clock supports pause, seek and resume without a jump", () => {
  const epoch = Date.parse("2026-03-20T12:00:00Z");
  const running = anchorSimulationClock(1000, epoch, 60);
  assert.equal(simulationTimeAt(running, 2000), epoch + 60_000);
  const paused = anchorSimulationClock(2000, epoch - 3_600_000, 0);
  assert.equal(simulationTimeAt(paused, 100000), epoch - 3_600_000);
  const resumed = anchorSimulationClock(100000, simulationTimeAt(paused, 100000), 1);
  assert.equal(simulationTimeAt(resumed, 101000), epoch - 3_599_000);
});

test("rotation uses signed simulation time deltas, including backward seeks and pause", () => {
  const rate = 360 / 86400;
  assert.equal(simulationRotationDelta(0, 3_600_000, rate), 15);
  assert.equal(simulationRotationDelta(3_600_000, 0, rate), -15);
  assert.equal(simulationRotationDelta(1000, 1000, rate), 0);
});

test("bounded UTC window crosses midnight and cursor clamps to the interval", () => {
  const center = Date.parse("2026-03-21T00:00:31Z");
  const window = analysisWindow(center, 6);
  assert.equal(new Date(window.startMs).toISOString(), "2026-03-20T21:00:00.000Z");
  assert.equal(new Date(window.endMs).toISOString(), "2026-03-21T03:00:00.000Z");
  assert.equal(cursorMinute(window.startMs, window.minutes, center), 181);
  assert.equal(cursorTime(window.startMs, window.minutes, -50), window.startMs);
  assert.equal(cursorTime(window.startMs, window.minutes, 500), window.endMs);
  assert.equal(cursorMinute(window.startMs, window.minutes, window.endMs + 100000), 360);
});

test("a position at a different or invalid time cannot satisfy a frozen cursor", () => {
  const at = Date.parse("2026-03-20T12:00:00.000Z");
  assert.equal(matchesCursorTime("2026-03-20T12:00:00+00:00", at), true);
  assert.equal(matchesCursorTime("2026-03-20T12:01:00Z", at), false);
  assert.equal(matchesCursorTime(null, at), false);
  assert.equal(matchesCursorTime("invalid", at), false);
});

test("window navigation seeks the shared cursor, retaining its relative offset", () => {
  const center = Date.parse("2026-03-21T00:00:00Z");
  const cursor = center + 15 * 60_000;
  const next = shiftAnalysisCursor(center, 1, cursor, 1);
  assert.deepEqual(next, {centerMs: center + 3_600_000, cursorMs: cursor + 3_600_000});
  assert.deepEqual(shiftAnalysisCursor(next.centerMs, 1, next.cursorMs, -1), {centerMs: center, cursorMs: cursor});
  const outside = center + 5 * 3_600_000;
  assert.deepEqual(shiftAnalysisCursor(center, 1, outside, 1), {centerMs: outside + 3_600_000, cursorMs: outside + 3_600_000});
});
