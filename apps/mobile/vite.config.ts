/// <reference types="vitest/config" />
import { defineConfig } from "vite"
import react from "@vitejs/plugin-react"
import { fileURLToPath } from "node:url"
import { themeChoiceCss } from "./theme-css"

const host = process.env.TAURI_DEV_HOST

export default defineConfig(({ mode }) => {
  // `vite build --mode qa` (pnpm build:qa) builds the Gravitre QA phone app's profile, as on desktop.
  if (mode === "qa") process.env.VITE_GRAVITRE_PROFILE = "qa"
  return {
  plugins: [react()],
  // Lets the Settings light/dark picker override the phone's colour scheme (theme-css.ts).
  css: { postcss: { plugins: [themeChoiceCss() as never] } },
  // The phone app shares the desktop companion's Tauri-free core and the web app's view models.
  // Shared screens live in apps/web; they use this app's own React.
  resolve: {
    dedupe: ["react", "react-dom"],
    alias: {
      "@web": fileURLToPath(new URL("../web", import.meta.url)),
      "@companion": fileURLToPath(new URL("../desktop/src/lib", import.meta.url)),
    },
  },
  test: { include: ["src/**/*.test.{ts,tsx}"], environment: "jsdom" },
  clearScreen: false,
  server: {
    port: 1430,
    strictPort: true,
    // Phones reach the dev server over the LAN address Tauri passes in.
    host: host || false,
    hmr: host ? { protocol: "ws", host, port: 1431 } : undefined,
    fs: { allow: [".."] },
    watch: { ignored: ["**/src-tauri/**"] },
  },
  envPrefix: ["VITE_", "TAURI_"],
  build: { target: "safari15", minify: "esbuild" },
}
})
