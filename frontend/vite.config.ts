import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import os from "node:os";
import http from "node:http";
import { defineConfig, type Plugin, type Connect } from "vite";
import viteReact from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { tanstackStart } from "@tanstack/react-start/plugin/vite";
import { nitro } from "nitro/vite";

const root =
  typeof import.meta.dirname === "string"
    ? import.meta.dirname
    : path.dirname(fileURLToPath(import.meta.url));

function loadHttps(): { cert: Buffer; key: Buffer } | undefined {
  const candidates: [string, string][] = [
    [path.join(root, "certs/dev-cert.pem"), path.join(root, "certs/dev-key.pem")],
    [path.join(root, "cert.crt"), path.join(root, "cert.key")],
    [path.join(root, "cert.pem"), path.join(root, "key.pem")],
  ];
  for (const [certPath, keyPath] of candidates) {
    try {
      if (fs.existsSync(certPath) && fs.existsSync(keyPath)) {
        console.log(`[vite] HTTPS using ${path.relative(root, certPath)}`);
        return {
          cert: fs.readFileSync(certPath),
          key: fs.readFileSync(keyPath),
        };
      }
    } catch {
      /* try next */
    }
  }
  console.warn(
    "[vite] No TLS cert found — HTTP only. Add cert.crt/cert.key or run: npm run certs",
  );
  return undefined;
}

const HOP_BY_HOP = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailers",
  "transfer-encoding",
  "upgrade",
  "host",
  "content-length",
]);

function cleanHeaders(
  src: http.IncomingHttpHeaders,
): http.OutgoingHttpHeaders {
  const out: http.OutgoingHttpHeaders = {};
  for (const [key, value] of Object.entries(src)) {
    if (!key || key.startsWith(":")) continue; // HTTP/2 pseudo-headers
    const lower = key.toLowerCase();
    if (HOP_BY_HOP.has(lower)) continue;
    if (value === undefined) continue;
    out[key] = value;
  }
  return out;
}

/**
 * Proxy /api and /thumb to Flask before TanStack Start / Nitro handle them.
 */
function makeFlaskProxyHandler(
  targetBase: string,
): Connect.NextHandleFunction {
  return (req, res, next) => {
    const url = req.url ?? "";
    if (!url.startsWith("/api") && !url.startsWith("/thumb")) {
      next();
      return;
    }

    const dest = new URL(url, targetBase);
    const headers = cleanHeaders(req.headers);
    headers.host = dest.host;

    // Flask only sees 127.0.0.1 without these — pass the browser's real address.
    const rawAddr =
      req.socket?.remoteAddress ||
      (typeof req.headers["x-forwarded-for"] === "string"
        ? req.headers["x-forwarded-for"].split(",")[0]
        : "") ||
      "";
    const clientIp = rawAddr.replace(/^::ffff:/, "").trim();
    if (clientIp) {
      headers["x-real-ip"] = clientIp;
      headers["x-forwarded-for"] = clientIp;
      headers["x-client-ip"] = clientIp;
    }

    const proxyReq = http.request(
      {
        protocol: dest.protocol,
        hostname: dest.hostname,
        port: dest.port || 80,
        path: dest.pathname + dest.search,
        method: req.method,
        headers,
      },
      (proxyRes) => {
        const resHeaders = cleanHeaders(
          proxyRes.headers as http.IncomingHttpHeaders,
        );
        // HTTP/2 forbids status messages (RFC7540 §8.1.2.4).
        res.statusCode = proxyRes.statusCode ?? 502;
        for (const [key, value] of Object.entries(resHeaders)) {
          if (value !== undefined) res.setHeader(key, value);
        }
        proxyRes.pipe(res);
      },
    );

    let clientAborted = false;
    // Long-lived /api/events streams would otherwise keep the upstream
    // connection open after the tab is gone.
    res.on("close", () => {
      if (res.writableFinished) return;
      clientAborted = true;
      proxyReq.destroy();
    });

    proxyReq.on("error", (err) => {
      // Destroying proxyReq emits a "socket hang up" error, not an upstream failure.
      if (clientAborted) return;
      console.error("[flask-proxy]", err.message);
      if (!res.headersSent) {
        res.statusCode = 502;
        res.setHeader("Content-Type", "application/json");
        res.end(
          JSON.stringify({
            error: "Flask proxy failed",
            detail: err.message,
          }),
        );
      }
    });

    req.pipe(proxyReq);
  };
}

/**
 * Proxy /api and /thumb to Flask for both `vite dev` and `vite preview`.
 * (Production static hosting still needs a reverse proxy or VITE_PLAYERCTL_API.)
 */
function flaskProxyPlugin(targetBase = "http://127.0.0.1:5000"): Plugin {
  const handler = makeFlaskProxyHandler(targetBase);
  return {
    name: "playerctl-flask-proxy",
    configureServer(server) {
      server.middlewares.use(handler);
    },
    configurePreviewServer(server) {
      server.middlewares.use(handler);
    },
  };
}

function lanUrlPlugin(): Plugin {
  return {
    name: "playerctl-lan-urls",
    configureServer(server) {
      server.httpServer?.once("listening", () => {
        const httpsOn = Boolean(server.config.server.https);
        const port = server.config.server.port ?? 8080;
        const scheme = httpsOn ? "https" : "http";
        try {
          const nets = os.networkInterfaces();
          const ips: string[] = [];
          for (const list of Object.values(nets)) {
            for (const n of list ?? []) {
              if (n.family === "IPv4" && !n.internal) ips.push(n.address);
            }
          }
          if (ips.length) {
            console.log("\n  PlayerCTL on your LAN:");
            for (const ip of ips) {
              console.log(`    ${scheme}://${ip}:${port}/`);
            }
            console.log("");
          }
        } catch {
          /* ignore */
        }
      });
    },
  };
}

const https = loadHttps();

export default defineConfig({
  // Flask serves this directory as the SPA (Simulplay package → /usr/share/simulplay/www).
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
  resolve: {
    tsconfigPaths: true,
  },
  server: {
    host: "0.0.0.0",
    port: 8080,
    strictPort: true,
    https,
    proxy: {
      "/api": { target: "http://127.0.0.1:5000", changeOrigin: true },
      "/thumb": { target: "http://127.0.0.1:5000", changeOrigin: true },
    },
  },
  preview: {
    host: "0.0.0.0",
    port: 8080,
    strictPort: true,
    https,
  },
  plugins: [
    flaskProxyPlugin(),
    lanUrlPlugin(),
    tailwindcss(),
    tanstackStart({
      // Client-only SPA so Flask can serve .output/public without a Node SSR server.
      spa: { enabled: true },
    }),
    nitro(),
    viteReact(),
  ],
});
