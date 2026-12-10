// Applies the light/dark choice from Settings before the first paint (src/lib/theme.ts keeps the key).
// A plain file, not inline, so the app's content security policy allows it.
try {
  var t = localStorage.getItem("gravitre.theme")
  if (t === "light" || t === "dark") document.documentElement.dataset.theme = t
} catch (e) {}
