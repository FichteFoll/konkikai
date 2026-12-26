import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import viteReact from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { appIcons } from "./app-icons";

const root =
  typeof import.meta.dirname === "string"
    ? import.meta.dirname
    : path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  root,
  publicDir: path.join(root, "public"),
  plugins: [
    tailwindcss(),
    viteReact(),
    appIcons(path.join(root, "public", "icons", "konkikai-wheel.svg")),
  ],
  resolve: {
    alias: {
      "@": path.join(root, "src"),
    },
  },
  build: {
    outDir: path.join(root, "dist-spa"),
    emptyOutDir: true,
    sourcemap: false,
    // Served from the local disk or the LAN, so the bundle size does not affect load times.
    chunkSizeWarningLimit: Number.POSITIVE_INFINITY,
  },
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": { target: "http://127.0.0.1:5000", changeOrigin: true },
      "/thumb": { target: "http://127.0.0.1:5000", changeOrigin: true },
    },
  },
});
