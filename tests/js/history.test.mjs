// Run: node --test tests/js/
import { test } from "node:test";
import assert from "node:assert/strict";
import { parseHistory, hasPriceChange, changePoints, historyGeometry, historySvg, nearestIndex, pointInfo, stepIndex } from "../../web/history.js";

const H = [["2026-11-09", 1900], ["2026-11-01", 2000], ["bad"], ["2026-11-13", 1900]];

test("parse, sort and detect changes", () => {
  const pts = parseHistory(H);
  assert.deepEqual(pts.map((p) => p.price), [2000, 1900, 1900]);
  assert.ok(hasPriceChange(pts));
  assert.ok(!hasPriceChange(parseHistory([["2026-11-01", 5], ["2026-11-03", 5]])));
  assert.deepEqual(changePoints(pts).map((p) => p.date), ["2026-11-01", "2026-11-09"]);
  assert.deepEqual(parseHistory(null), []);
});

test("geometry: time on x, lower price lower on screen, step path", () => {
  const geo = historyGeometry(parseHistory(H), { width: 120, height: 60, pad: { l: 0, r: 0, t: 10, b: 10 } });
  const [a, b, c] = geo.points;
  assert.equal(a.x, 0);
  assert.equal(c.x, 120);
  assert.equal(b.x, 80); // day 8 of 12
  assert.ok(b.y > a.y); // cheaper = lower
  assert.ok(a.y >= 10 && b.y <= 50); // headroom keeps it inside the plot
  assert.match(geo.path, /^M0 [\d.]+ H80 V[\d.]+ H120 V[\d.]+$/);
  assert.equal(geo.days, 12);
  assert.equal(nearestIndex(geo.points, 70), 1);
  assert.equal(nearestIndex(geo.points, 110), 2);
});

test("same-day points spread by index; labels are escaped", () => {
  const geo = historyGeometry(parseHistory([["2026-11-01", 1], ["2026-11-01", 2]]), { width: 100, height: 50 });
  assert.ok(geo.points[1].x > geo.points[0].x);
  const svg = historySvg(geo, (v) => `<${v}>`, (d) => d);
  assert.ok(svg.includes("&lt;1&gt;") && !svg.includes("<1>"));
  assert.equal((svg.match(/class="hist-dot"/g) || []).length, 2);
});

test("readout info and keyboard stepping", () => {
  const pts = parseHistory([["2026-11-01", 2000], ["2026-11-09", 1900], ["2026-11-13", 1900]]);
  assert.deepEqual(pointInfo(pts, 0), { price: 2000, date: "2026-11-01", delta: null, kind: "first" });
  assert.equal(pointInfo(pts, 1).kind, "change");
  assert.ok(Math.abs(pointInfo(pts, 1).delta - -5) < 1e-9);
  assert.equal(pointInfo(pts, 2).kind, "same");
  assert.equal(stepIndex("ArrowLeft", 0, 3), 0); // clamped
  assert.equal(stepIndex("ArrowRight", 1, 3), 2);
  assert.equal(stepIndex("Home", 2, 3), 0);
  assert.equal(stepIndex("End", 0, 3), 2);
  assert.equal(stepIndex("Enter", 1, 3), null);
});
