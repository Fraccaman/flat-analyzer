// Interface language.
//
// The English text is the key: t("Show more") returns the translation from the
// dictionary of the page language (locales/<code>/index.js), or the text itself
// when there is none, so a missing translation falls back to English. {name}
// placeholders are filled from `vars`. translatePage() translates the static
// text of the HTML; the scripts pass everything they render through t().
//
// Adding a language: an entry in LANGUAGES and a locales/<code>/ folder shaped like
// locales/it/ (tests/js/i18n.test.mjs then checks that it is complete).
//
// The page language is, in order: ?lang=<code> in the URL (remembered), the choice
// saved by the language button, the browser's preferred languages, English. Only
// that language's dictionary is downloaded.

/** Supported languages, in the order the language button cycles through them. */
export const LANGUAGES = {
  en: { name: "English", locale: "en-GB", switchTo: "Switch to English" },
  it: { name: "Italiano", locale: "it-CH", switchTo: "Passa all'italiano" },
};
/** The language the texts are written in (it needs no dictionary). */
export const SOURCE_LANG = "en";
const STORAGE_KEY = "flatprice.lang";

const supported = (code) => Object.hasOwn(LANGUAGES, code);

function detect() {
  if (typeof window === "undefined") return SOURCE_LANG; // node (tests)
  try {
    const fromUrl = new URLSearchParams(window.location.search).get("lang");
    if (supported(fromUrl)) {
      localStorage.setItem(STORAGE_KEY, fromUrl);
      return fromUrl;
    }
    const saved = localStorage.getItem(STORAGE_KEY);
    if (supported(saved)) return saved;
  } catch {
    /* storage unavailable */
  }
  const prefs = navigator.languages?.length ? navigator.languages : [navigator.language || SOURCE_LANG];
  return prefs.map((p) => String(p).toLowerCase().split("-")[0]).find(supported) || SOURCE_LANG;
}

/** The page language and its locale (dates; numbers keep the Swiss 1'234 grouping). */
export const LANG = detect();
export const LOCALE = LANGUAGES[LANG].locale;

async function loadDictionary(code) {
  if (code === SOURCE_LANG) return {};
  try {
    return (await import(`./locales/${code}/index.js`)).default;
  } catch (err) {
    console.error(`i18n: no dictionary for "${code}", showing English`, err);
    return {};
  }
}
// Top-level await: the modules importing this one run once the dictionary is in.
const DICT = await loadDictionary(LANG);

const fill = (s, vars) => (vars ? s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m)) : s);

/** `text` in the page language, with {name} placeholders replaced from `vars`. */
export const t = (text, vars) => fill(DICT[text] || text, vars);

/**
 * t() for a text whose translation depends on where it is shown: looks up the key
 * "context|text" (e.g. "verdict|Fair" is "In linea", while "Fair" is "Equo").
 */
export const tc = (context, text, vars) => fill(DICT[`${context}|${text}`] || text, vars);

const ATTRS = ["placeholder", "title", "aria-label"];

/** Translate the static text of the page: text nodes, a few attributes, title and description. */
export function translatePage() {
  document.documentElement.lang = LANG;
  if (LANG === SOURCE_LANG) return;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
    acceptNode: (n) => (n.parentElement?.closest("script, style, svg") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
  });
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const key = n.nodeValue.trim();
    if (key && t(key) !== key) n.nodeValue = n.nodeValue.replace(key, t(key));
  }
  for (const el of document.body.querySelectorAll(ATTRS.map((a) => `[${a}]`).join(","))) {
    for (const a of ATTRS) if (el.hasAttribute(a)) el.setAttribute(a, t(el.getAttribute(a)));
  }
  const desc = document.querySelector('meta[name="description"]');
  if (desc) desc.content = t(desc.content);
  document.title = document.title
    .split(" · ")
    .map((p) => t(p))
    .join(" · ");
}

/** Language button: shows the next language and switches to it (reloads the page). */
export function initLangButton(button) {
  if (!button) return;
  const codes = Object.keys(LANGUAGES);
  const next = codes[(codes.indexOf(LANG) + 1) % codes.length];
  button.textContent = next.toUpperCase();
  button.lang = next;
  button.title = LANGUAGES[next].name;
  button.setAttribute("aria-label", LANGUAGES[next].switchTo);
  button.addEventListener("click", () => {
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch {
      /* storage unavailable: the URL parameter carries the choice */
    }
    const url = new URL(window.location.href);
    url.searchParams.set("lang", next);
    window.location.replace(url.href);
  });
}
