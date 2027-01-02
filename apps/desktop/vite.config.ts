/// <reference types="vitest/config" />
import { defineConfig } from "vite"
import react from "@vitejs/plugin-react"
import { fileURLToPath } from "node:url"

const host = process.env.TAURI_DEV_HOST

export default defineConfig(({ mode }) => {
  // `vite build --mode qa` (pnpm build:qa, run by tauri.qa.conf.json) always builds the QA profile.
  // Vite reads VITE_* from process.env after this config runs.
  if (mode === "qa") process.env.VITE_GRAVITRE_PROFILE = "qa"
  return {
  plugins: [react()],
  // Pure view-model modules shared with the web app (no web-only imports).
  // Shared screens live in apps/web; they use this app's own React.
  resolve: {
    dedupe: ["react", "react-dom"],
    alias: { "@web": fileURLToPath(new URL("../web", import.meta.url)) },
  },
  // Vitest owns src/**; tests/*.mjs run under node:test (pnpm test runs both).
  test: { include: ["src/**/*.test.{ts,tsx}"] },
  clearScreen: false,
  server: {
    port: 1420,
    strictPort: true,
    host: host || false,
    hmr: host
      ? {
          protocol: "ws",
          host,
          port: 1421,
        }
      : undefined,
    fs: { allow: [".."] },
    watch: {
      ignored: ["**/src-tauri/**"],
    },
  },
  envPrefix: ["VITE_", "TAURI_"],
  build: {
    target: process.env.TAURI_ENV_PLATFORM === "windows" ? "chrome105" : "safari13",
    minify: !process.env.TAURI_DEBUG ? "esbuild" : false,
    sourcemap: !!process.env.TAURI_DEBUG,
  },
}
})
