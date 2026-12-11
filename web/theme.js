// Colour theme button (auto -> light -> dark), shared by index.html and estimate.html.
// The stored choice is applied before paint by the inline script in each page's <head>.

import { t } from "./i18n.js";

const THEME_KEY = "flatprice.theme";
const THEMES = ["auto", "light", "dark"];

function currentTheme() {
  const theme = document.documentElement.dataset.theme;
  return theme === "light" || theme === "dark" ? theme : "auto";
}

function applyTheme(theme, button) {
  if (theme === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
  try {
    theme === "auto" ? localStorage.removeItem(THEME_KEY) : localStorage.setItem(THEME_KEY, theme);
  } catch {
    /* storage unavailable */
  }
  const name = t(theme);
  button.title = t("Colour theme: {theme} (click to change)", { theme: name });
  button.setAttribute("aria-label", t("Colour theme: {theme}", { theme: name }));
}

/** Label `button` with the current theme and cycle the theme on click. */
export function initThemeButton(button) {
  applyTheme(currentTheme(), button);
  button.addEventListener("click", () => applyTheme(THEMES[(THEMES.indexOf(currentTheme()) + 1) % THEMES.length], button));
}
