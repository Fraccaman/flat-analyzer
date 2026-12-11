// web/i18n.js + web/locales/: every language has a complete dictionary.
import { test } from "node:test";
import assert from "node:assert/strict";
import { t, tc, LANG, LANGUAGES, SOURCE_LANG } from "../../web/i18n.js";
import { textKeys } from "./i18n-keys.mjs";

const KEYS = textKeys();
const placeholders = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
const tags = (s) => s.match(/<\/?\w+>/g) || [];

for (const code of Object.keys(LANGUAGES).filter((c) => c !== SOURCE_LANG)) {
  const { default: dict, PARTS } = await import(`../../web/locales/${code}/index.js`);

  test(`${code}: every text the pages show is translated`, () => {
    const missing = [...KEYS.keys()].filter((k) => !(k in dict));
    const where = (k) => `${JSON.stringify(k)}  (${[...KEYS.get(k)].join(", ")})`;
    assert.deepEqual(missing, [], `missing in web/locales/${code}/:\n${missing.map(where).join("\n")}`);
  });

  test(`${code}: no unused translations`, () => {
    const unused = Object.keys(dict).filter((k) => !KEYS.has(k));
    assert.deepEqual(unused, [], `unused keys in web/locales/${code}/:\n${unused.join("\n")}`);
  });

  test(`${code}: each text is in one file only`, () => {
    const seen = new Map();
    for (const [part, entries] of Object.entries(PARTS)) {
      for (const k of Object.keys(entries)) {
        assert.ok(!seen.has(k), `${JSON.stringify(k)} is in both ${seen.get(k)}.js and ${part}.js`);
        seen.set(k, part);
      }
    }
  });

  test(`${code}: translations keep the placeholders and the HTML tags`, () => {
    for (const [k, v] of Object.entries(dict)) {
      assert.ok(typeof v === "string" && v.trim(), `empty translation: ${k}`);
      assert.deepEqual(placeholders(v), placeholders(k), `placeholders differ: ${k}`);
      assert.deepEqual(tags(v), tags(k), `tags differ: ${k}`);
    }
  });
}

test("languages: a date locale, a name and a switch label each", () => {
  assert.ok(LANGUAGES[SOURCE_LANG]);
  for (const [code, l] of Object.entries(LANGUAGES)) {
    assert.match(l.locale, new RegExp(`^${code}-`), code);
    assert.ok(l.name && l.switchTo, code);
  }
});

test("t() falls back to the English text and fills placeholders", () => {
  assert.equal(LANG, SOURCE_LANG); // no window under node
  assert.equal(t("no such text {n}", { n: 3 }), "no such text 3");
  assert.equal(t("{a} and {b}", { a: 1 }), "1 and {b}");
  assert.equal(tc("verdict", "Fair"), "Fair");
});
