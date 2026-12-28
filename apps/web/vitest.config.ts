import { defineConfig } from "vitest/config"
import path from "node:path"

export default defineConfig({
  test: {
    environment: "node",
    // `.tsx` was missing, so every component test in __tests__ was collected by
    // nobody and silently reported nothing -- knowledge-citation-card.test.tsx had
    // never run once. A test that cannot fail is worse than no test.
    // Tests beside their module (lib/**) were likewise never collected: five, including the
    // DEC-016/DEC-017 voice proxy audit. __tests__/meta/every-test-file-runs.test.ts keeps this list honest.
    include: ["__tests__/**/*.test.{ts,tsx}", "lib/**/*.test.{ts,tsx}"],
    setupFiles: ["./__tests__/setup.ts"],
  },
  resolve: {
    alias: {
      // Desktop and phone modules import shared web files this way; some tests here load them.
      "@web": path.resolve(__dirname, "."),
      "@": path.resolve(__dirname, "."),
    },
  },
})
