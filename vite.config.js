import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The frontend never calls the API with an absolute localhost URL — it calls /api,
// and Vite (dev) or the reverse proxy (deploy) forwards it. That keeps the same
// build working behind any preview host without CORS games in the browser.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    port: 5173,
    strictPort: true,
    allowedHosts: true,
    proxy: {
      "/api": {
        target: process.env.API_TARGET || "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
  preview: { host: "0.0.0.0", port: 5173, allowedHosts: true },
  build: {
    outDir: "dist",
    sourcemap: false,
    rollupOptions: {
      output: {
        manualChunks: {
          react: ["react", "react-dom", "react-router-dom"],
          charts: ["recharts"],
        },
      },
    },
  },
});
