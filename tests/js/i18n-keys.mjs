// The texts the web pages show, i.e. the keys every dictionary in web/locales/ needs
// (used by i18n.test.mjs). They come from three places:
//   - string literals in the first argument of t(...) and tc("context", "text") in
//     the page scripts,
//   - the static text of the HTML pages (what i18n.js translatePage() looks up),
//   - the labels of the data modules that the scripts pass to t() at runtime.
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { OFFERS } from "../../web/offers.js";
import { VERDICTS, KINDS } from "../../web/deal.js";
import { ROOM_BANDS, LAKE_BANDS, CENTER_BANDS, PREMIUMS } from "../../web/insights-stats.js";

const WEB = new URL("../../web/", import.meta.url).pathname;
const read = (f) => readFileSync(join(WEB, f), "utf8");

// Static text that reads the same in every language (brand, units, codes).
const SAME = new Set(["Ticino Flat Deals", "CHF", "(CHF", "m²", "IT", "EN", "Min", "Max"]);
/** True when `s` has words to translate (not only numbers, symbols or placeholders). */
const needsWords = (s) => /[A-Za-z]/.test(s.replace(/\{\w+\}/g, "")) && !SAME.has(s);

/** Index just past the string / template literal that opens at `i`. */
function skipString(src, i) {
  const q = src[i];
  for (i++; i < src.length && src[i] !== q; i++) if (src[i] === "\\") i++;
  return i;
}

/** Source text of the first argument of the call whose "(" is at `open`. */
function firstArg(src, open) {
  let depth = 0;
  for (let i = open; i < src.length; i++) {
    const c = src[i];
    if (c === '"' || c === "'" || c === "`") i = skipString(src, i);
    else if ("([{".includes(c)) depth++;
    else if (")]}".includes(c) && --depth === 0) return src.slice(open + 1, i);
    else if (c === "," && depth === 1) return src.slice(open + 1, i);
  }
  throw new Error(`unbalanced call at ${open}`);
}

/** String literals in `code`, except the operands of comparisons (offer === "buy"). */
const literals = (code) =>
  [...code.matchAll(/"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'/g)]
    .filter((m) => !/[=!]==?\s*$/.test(code.slice(0, m.index)))
    .map((m) => (m[1] ?? m[2]).replace(/\\(.)/g, "$1"));

function scriptKeys(src) {
  const keys = [];
  for (const m of src.matchAll(/(?<![\w.$])t\(/g)) keys.push(...literals(firstArg(src, m.index + 1)));
  for (const m of src.matchAll(/(?<![\w.$])tc\(\s*"([^"]+)",\s*"([^"]+)"/g)) keys.push(`${m[1]}|${m[2]}`);
  return keys;
}

const decode = (s) => s.replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'");

function htmlKeys(html) {
  const keys = html.match(/<title>([^<]*)<\/title>/)[1].split(" · ").map(decode);
  const desc = html.match(/<meta name="description" content="([^"]*)"/);
  if (desc) keys.push(decode(desc[1]));
  const body = html.replace(/<head>[\s\S]*<\/head>/, "").replace(/<(script|style|svg)\b[\s\S]*?<\/\1>/g, "").replace(/<!--[\s\S]*?-->/g, "");
  for (const m of body.matchAll(/\b(?:placeholder|title|aria-label)="([^"]*)"/g)) keys.push(decode(m[1]));
  for (const m of body.matchAll(/>([^<]+)</g)) keys.push(decode(m[1].trim()));
  return keys;
}

function dataKeys() {
  const keys = ["auto", "light", "dark", "single", "married"]; // theme names, tax filing
  for (const o of Object.values(OFFERS)) keys.push(...Object.values(o.text).filter(Boolean));
  for (const v of VERDICTS) keys.push(`verdict|${v.label}`, `verdict|${v.short}`);
  for (const k of Object.values(KINDS)) keys.push(k.label, k.title);
  for (const b of [...ROOM_BANDS, ...LAKE_BANDS, ...CENTER_BANDS, ...PREMIUMS]) keys.push(b.label);
  return keys;
}

/** Map text -> Set of where it is used ("app.js", "index.html", ..., "data"). */
export function textKeys() {
  const out = new Map();
  const add = (source, keys) => {
    for (const k of keys.filter(needsWords)) (out.get(k) || out.set(k, new Set()).get(k)).add(source);
  };
  for (const f of readdirSync(WEB).filter((n) => n.endsWith(".js") && n !== "i18n.js")) add(f, scriptKeys(read(f)));
  for (const f of readdirSync(WEB).filter((n) => n.endsWith(".html"))) add(f, htmlKeys(read(f)));
  add("data", dataKeys());
  return out;
}
