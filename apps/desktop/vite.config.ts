/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// @ts-expect-error process is a nodejs global
const host = process.env.TAURI_DEV_HOST;

/**
 * The Content-Security-Policy the dev server sends, mirroring `devCsp` in `src-tauri/tauri.conf.json`.
 *
 * Tauri only delivers a CSP as a response header on assets served over its own protocol, and on
 * Windows desktop it does not proxy the dev server at all - the webview navigates straight to
 * http://localhost:1420, which this server answers. So `devCsp` never reaches the page during
 * `tauri dev`, which is the mode `start.bat` uses exclusively, and the development half of the CSP
 * fix was inert. Sending the header here is what makes it real.
 *
 * Kept identical to `devCsp` on purpose: one policy, stated twice, because the two halves are
 * enforced by different processes.
 *
 * `'unsafe-inline'` in script-src is required and is not a leftover: Vite serves the React Refresh
 * preamble as an inline module script, so without it `tauri dev` does not start at all.
 */
const DEV_CSP = [
  "default-src 'self'",
  "script-src 'self' 'unsafe-inline'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  `connect-src 'self' ipc: http://ipc.localhost https://ipc.localhost http://127.0.0.1:8765 ws://127.0.0.1:8765 ws://localhost:1420 ws://localhost:1421${host ? ` ws://${host}:1421` : ""}`,
].join("; ");

// https://vite.dev/config/
export default defineConfig(async () => ({
  plugins: [react()],

  // Vite options tailored for Tauri development and only applied in `tauri dev` or `tauri build`
  //
  // 1. prevent Vite from obscuring rust errors
  clearScreen: false,
  // 2. tauri expects a fixed port, fail if that port is not available
  server: {
    port: 1420,
    strictPort: true,
    host: host || false,
    // Tauri's own devCsp never reaches this page on Windows desktop, so the dev server sends it.
    headers: {
      "Content-Security-Policy": DEV_CSP,
    },
    hmr: host
      ? {
          protocol: "ws",
          host,
          port: 1421,
        }
      : undefined,
    watch: {
      // 3. tell Vite to ignore watching `src-tauri`
      ignored: ["**/src-tauri/**"],
    },
  },
  test: {
    globals: true,
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
    include: ["src/test/**/*.test.{ts,tsx}"],
  },
}));
