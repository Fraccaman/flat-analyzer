// Number formatting and escaping. No DOM, so the modules that use it can be tested with node
// (ui.js re-exports it for the page scripts).

export const isNum = (v) => typeof v === "number" && Number.isFinite(v);
export const nf0 = new Intl.NumberFormat("de-CH", { maximumFractionDigits: 0 });
export const nf1 = new Intl.NumberFormat("de-CH", { maximumFractionDigits: 1, minimumFractionDigits: 1 });
/** Amount without currency, "–" when unknown (1'234). */
export const chf = (v) => (isNum(v) ? nf0.format(v) : "–");
/** An estimated amount, to the precision an estimate has: CHF 10 for rents, CHF 1'000 for sale prices. */
export function approx(v) {
  if (!isNum(v)) return "–";
  const step = Math.abs(v) >= 25000 ? 1000 : 10;
  return nf0.format(Math.round(v / step) * step);
}
export const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
/** +1'234 / −1'234 with a real minus sign, "0" when it rounds to nothing, "–" when unknown. */
export function signed(v, digits = 0, suffix = "") {
  if (!isNum(v)) return "–";
  const s = digits ? nf1.format(Math.abs(v)) : nf0.format(Math.abs(v));
  if (Math.abs(v) < (digits ? 0.05 : 0.5)) return "0" + suffix;
  return (v > 0 ? "+" : "−") + s + suffix;
}
