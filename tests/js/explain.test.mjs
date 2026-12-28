// web/explain.js: the codes of flatprice/analysis/explain.py as sentences.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as E from "../../web/explain.js";
import { KINDS } from "../../web/deal.js";

const { CHECK_CODES, PRO_CODES, rankText, questionsText, savingParts } = E;
// The Swiss thousands separator is ' or ’ depending on the ICU version.
const plain = (v) => (typeof v === "string" ? v.replaceAll("\u2019", "'") : Array.isArray(v) ? v.map(plain) : v);
const wrap = (f) => (...a) => plain(f(...a));
const [checkTexts, proTexts, standingText, rangeText, noVerdictText, whyHtml] = [
  E.checkTexts, E.proTexts, E.standingText, E.rangeText, E.noVerdictText, E.whyHtml,
].map(wrap);

const py = (f) => readFileSync(new URL(`../../flatprice/analysis/${f}`, import.meta.url), "utf8");
const codesOf = (name) => [...py("explain.py").match(new RegExp(`^${name} = \\(([\\s\\S]*?)\\)`, "m"))[1].matchAll(/"(\w+)"/g)].map((m) => m[1]);

const flat = (o = {}) => ({
  key: "a:1", scorable: true, suspicious: false, listing_kind: "regular", verdict: "great", municipality: "Lugano",
  price: 1500, price_net: 1300, fair_price: 2000, deal_pct: -25, shrink_k: 0.5, price_lo: 1493, price_hi: 2680,
  living_space_m2: 120, rooms: 4.5, n_comps: 3, hedonic_price: 2000, comps_price: 1950, cheaper_than: 97.4,
  fair_price_no_size: 1600, fair_price_plain_words: 1580, building_n: 3, building_dev_log: Math.log(0.85),
  price_drop_pct: 5, n_relists: 4, place_conflict: "Paradiso", checks: [], pros: [], n_checks: 0,
  comps_detail: [
    { key: "a:2", price: 2100, adjusted: 2050, m2: 125, rooms: 4.5, active: true },
    { key: "b:3", price: 2100, adjusted: 2050, m2: 125, rooms: 4.5, active: true },
    { key: "a:4", price: 1400, adjusted: 1450, m2: 112, rooms: 4, active: false },
  ],
  ...o,
});

test("every code Python can give has a sentence, for rentals and sales", () => {
  assert.deepEqual(CHECK_CODES, codesOf("CHECKS"));
  assert.deepEqual(PRO_CODES, codesOf("PROS"));
  for (const buy of [false, true]) {
    const all = [...checkTexts(flat({ checks: CHECK_CODES }), { buy }), ...proTexts(flat({ pros: PRO_CODES }), { buy })];
    assert.equal(all.length, CHECK_CODES.length + PRO_CODES.length);
    for (const s of all) {
      assert.match(s, /^[A-Z0-9].*\.$/, s);
      assert.doesNotMatch(s, /undefined|NaN|null|[{}–]/, s);
      assert.doesNotMatch(s, /hedonic|sigma|probab|chance|likely a deal/i, s);
    }
  }
  assert.deepEqual(checkTexts(flat({ checks: ["a_future_code", "toString"] })), []);
  assert.deepEqual(checkTexts(flat({ checks: undefined })), []);
});

test("every listing kind Python can give has a label and an explanation", () => {
  const kinds = new Set([...py("fair_price.py").matchAll(/^\s+kind\[.*?\] = "(\w+)"|\] = "(abroad)"$/gm)].map((m) => m[1] || m[2]));
  assert.ok(kinds.size >= 8, [...kinds].join());
  for (const k of kinds) assert.ok(KINDS[k]?.label && KINDS[k]?.title, k);
});

test("sentences carry the listing's own numbers", () => {
  const one = (code, o) => checkTexts(flat({ checks: [code], ...o }))[0];
  assert.equal(one("size_dependent"), "Without the stated 120 m², the estimate is CHF 1'600: check the size.");
  assert.match(one("place_remote"), /Val Colla/);
  assert.match(one("loc_approx"), /only the centre of the town/);
  assert.match(whyHtml(flat({ place_unknown: true, checks: ["loc_approx"], n_checks: 1 })), /names no quarter/);
  assert.match(one("place_conflict"), /names Paradiso, but we place the flat in Lugano/);
  assert.match(one("building_low"), /^3 other flats in this building are also about 15% below/);
  assert.match(one("building_low", { deal_pct: 4 }), /^3 other flats in this building are about 15% below/);
  assert.match(one("comps_spread"), /CHF 1'450 to 2'050/);
  assert.equal(one("comps_spread", { comps_detail: [] }), "Comparable flats ask very different prices.");
  assert.match(one("unusual", { n_comps: 0 }), /^No comparable flats/);
  assert.match(one("unusual", { n_comps: 1 }), /^Only 1 comparable flat was/);
  assert.match(one("unusual", { n_comps: 2 }), /^Only 2 comparable flats were/);
  assert.match(one("unusual", { n_comps: 8, living_space_m2: 400, rooms: 6.5 }), /this large \(400 m², 6\.5 rm\)/);
  const pro = (code, o) => proTexts(flat({ pros: [code], ...o }))[0];
  assert.match(pro("below_building"), /−25% against the estimate, the 3 other flats there −15% on average/);
  assert.match(pro("below_building", { building_n: 1 }), /the other flat there −15%\.$/);
  assert.match(pro("costs_known"), /CHF 1'300 \+ 200/);
  assert.equal(pro("costs_known", { price_net: null }), "The ad states rent and utilities separately.");
});

test("trust line: a rank among listings, never 100%, and the number of questions", () => {
  assert.equal(rankText(flat()), "cheaper than 97%");
  assert.equal(rankText(flat({ cheaper_than: 100 })), "cheaper than 99%");
  assert.equal(rankText(flat({ cheaper_than: 11.5 })), "pricier than 88%");
  assert.equal(rankText(flat({ cheaper_than: 0 })), "pricier than 99%");
  assert.equal(rankText(flat({ cheaper_than: null })), null);
  assert.equal(rankText(flat({ scorable: false })), null);
  assert.deepEqual([0, 1, 2].map((n) => questionsText(flat({ n_checks: n }))), ["no open questions", "1 open question", "2 open questions"]);
  assert.equal(questionsText(flat({ n_checks: undefined })), null);
  assert.equal(standingText(flat()), "25% below the estimate; for what it is, cheaper than 97% of the listings.");
  assert.equal(standingText(flat({ deal_pct: 0.2, cheaper_than: null })), "At the estimate.");
  assert.equal(rangeText(flat()), "8 in 10 flats like this ask CHF 1'490 to 2'680.");
});

test("listings without a verdict say why, and show neither pros, checks nor a saving", () => {
  assert.equal(noVerdictText(flat()), null);
  assert.equal(noVerdictText(flat({ listing_kind: "takeover" })), null);
  const off = (o) => flat({ scorable: false, verdict: null, checks: ["no_size"], pros: ["price_cut"], n_checks: 1, ...o });
  assert.match(noVerdictText(off({ listing_kind: "room" })), /^No verdict\. A room in a shared flat/);
  assert.match(noVerdictText(off({ suspicious: true, deal_pct: -67 })), /at only CHF 1'500, 67% below the estimate/);
  assert.match(noVerdictText(off({ suspicious: true, listing_kind: "takeover", deal_pct: -67 })), /67% below/);
  assert.match(noVerdictText(off({ data_suspect: true, suspicious: true })), /look manipulated/);
  assert.match(noVerdictText(off({ fair_price: null, deal_pct: null })), /too little to estimate/);
  const l = off({ listing_kind: "room" });
  assert.equal(whyHtml(l).match(/<li>/g), null);
  assert.match(whyHtml(l), /shared flat/);
  assert.equal(rangeText(l), null);
  assert.equal(standingText(l), null);
  assert.equal(savingParts(l), null);
});

test("the headings follow the verdict", () => {
  const l = flat({ pros: ["price_cut"], checks: ["loc_approx"], n_checks: 1 });
  assert.match(whyHtml(l), /Why the price looks low[\s\S]*Check first/);
  assert.match(whyHtml({ ...l, verdict: "over" }), /In its favour[\s\S]*Check first/);
  assert.match(whyHtml(flat()), /No open questions in the ad itself/);
});

test("saving: the shrunk part of the gap, without the tax", () => {
  const s = savingParts(flat({ tax_delta_month: -500 }));
  assert.equal(s.gap, 500);
  assert.equal(s.share, 50);
  assert.ok(Math.abs(s.saving - 2000 * (1 - Math.sqrt(0.75))) < 1e-9);
});

test("text from the ads is escaped", () => {
  const evil = `"><img src=x onerror=alert(1)>`;
  const l = flat({ place_conflict: evil, municipality: evil, checks: CHECK_CODES, pros: PRO_CODES, n_checks: 16 });
  for (const html of [whyHtml(l), whyHtml(l, { buy: true })]) assert.doesNotMatch(html, /<img/);
});
