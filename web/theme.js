// Colour theme button (auto -> light -> dark), shared by index.html and estimate.html.
// The stored choice is applied before paint by the inline script in each page's <head>.

const THEME_KEY = "flatprice.theme";
const THEMES = ["auto", "light", "dark"];

function currentTheme() {
  const t = document.documentElement.dataset.theme;
  return t === "light" || t === "dark" ? t : "auto";
}

function applyTheme(t, button) {
  if (t === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = t;
  try {
    t === "auto" ? localStorage.removeItem(THEME_KEY) : localStorage.setItem(THEME_KEY, t);
  } catch {
    /* storage unavailable */
  }
  button.title = `Colour theme: ${t} (click to change)`;
  button.setAttribute("aria-label", `Colour theme: ${t}`);
}

/** Label `button` with the current theme and cycle the theme on click. */
export function initThemeButton(button) {
  applyTheme(currentTheme(), button);
  button.addEventListener("click", () => applyTheme(THEMES[(THEMES.indexOf(currentTheme()) + 1) % THEMES.length], button));
}
