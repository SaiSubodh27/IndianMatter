import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "path";

// The browser only needs same-origin application routes. Keep service targets server-side.
const proxy = {
  "^/((api|cif/api)/|score(?:[?]|$)|health/hi(?:[?]|$))": {
    target: process.env.API_UPSTREAM || "http://127.0.0.1:8000",
  },
  "^/chat(?:[?]|$)": {
    target: process.env.TOPATH_UPSTREAM || "http://127.0.0.1:8000",
  },
};

// https://vitejs.dev/config/
export default defineConfig({
  server: { proxy },
  preview: { proxy },
  plugins: [
    react(),
    // Vite's built-in SPA fallback runs after proxy middleware.
  ],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
});
