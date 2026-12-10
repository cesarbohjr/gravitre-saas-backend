/*
 * Build step for the light/dark picker. The stylesheets say dark (and a few light) styles with
 * `@media (prefers-color-scheme: …)`, which a page can't override. This PostCSS plugin rewrites each
 * such block into two:
 *   - the media block stays, scoped to `:root:not([data-theme="<other>"])`, so System follows the phone;
 *   - a copy outside the media, scoped to `:root[data-theme="<this>"]`, so a chosen theme always applies.
 * <html> carries data-platform as well, so selectors that start with it (or with :root / html) get
 * the theme attribute on the same element rather than on an ancestor. The added condition sits in
 * :where() so it adds no specificity: every rule keeps the weight it had, and the cascade (an Android
 * rule beating a generic dark one, say) is exactly what it was before the picker.
 * Any media query that mixes a colour scheme with something else fails the build instead of being
 * half-handled.
 */
type Rule = { selectors: string[]; type: string }
type Container = { walkRules(cb: (r: Rule) => void): void; clone(): Container; nodes: unknown[] }
type AtRule = Container & { params: string; after(nodes: unknown[]): void; error(msg: string): Error }
type Root = { walkAtRules(name: string, cb: (a: AtRule) => void): void }

const SCHEME = /\(\s*prefers-color-scheme:\s*(dark|light)\s*\)/

export function scopeSelector(selector: string, attr: string): string {
  const s = selector.trim()
  const root = s.match(/^(:root|html)(?![\w-])/)
  if (root) return `${root[1]}:where(${attr})${s.slice(root[1].length)}`
  if (s.startsWith("[data-platform")) return `:where(:root${attr})${s}`
  return `:where(:root${attr}) ${s}`
}

export function themeChoiceCss() {
  return {
    postcssPlugin: "gravitre-theme-choice",
    Once(root: Root) {
      const found: AtRule[] = []
      root.walkAtRules("media", (at) => { if (SCHEME.test(at.params)) found.push(at) })
      for (const at of found) {
        const scheme = at.params.match(SCHEME)![1]
        if (at.params.replace(SCHEME, "").trim()) throw at.error(`theme-css: mixed media query "${at.params}" isn't supported`)
        const other = scheme === "dark" ? "light" : "dark"
        const forced = at.clone()
        at.walkRules((r) => { r.selectors = r.selectors.map((s) => scopeSelector(s, `:not([data-theme="${other}"])`)) })
        forced.walkRules((r) => { r.selectors = r.selectors.map((s) => scopeSelector(s, `[data-theme="${scheme}"]`)) })
        at.after(forced.nodes)
      }
    },
  }
}
