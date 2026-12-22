import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The API serves the built UI at /app. In development Vite serves it and forwards
// API calls to uvicorn on :8000 (same origin, so the session cookie just works).
const api = "http://127.0.0.1:8000";
const apiPaths = ["/auth", "/admin", "/ask", "/cases", "/simulate", "/review", "/review-queue", "/feedback", "/traces", "/memory", "/health", "/ready"];

export default defineConfig({
  base: "/app/",
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": path.resolve(__dirname, "./src") } },
  server: { port: 5173, proxy: Object.fromEntries(apiPaths.map((p) => [p, api])) },
  // assetsInlineLimit 0: fonts stay files, so the CSP can keep font-src 'self' (no data: URLs)
  build: {
    outDir: "dist",
    sourcemap: false,
    chunkSizeWarningLimit: 700,
    assetsInlineLimit: 0,
    // auth-redirect.html: the page Entra ID returns the sign-in popup to (MSAL redirect bridge)
    rollupOptions: { input: { main: path.resolve(__dirname, "index.html"), redirect: path.resolve(__dirname, "auth-redirect.html") } },
  },
});
