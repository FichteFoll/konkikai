import { readFileSync } from "node:fs";
import { Resvg } from "@resvg/resvg-js";
import type { Plugin } from "vite";

const BACKGROUND = "#0b0b0c";

/** Wraps the icon in an opaque square with the icon inside the maskable safe zone. */
function maskable(svg: string): string {
  const href = `data:image/svg+xml;base64,${Buffer.from(svg).toString("base64")}`;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
  <rect width="100" height="100" fill="${BACKGROUND}"/>
  <image href="${href}" x="15" y="15" width="70" height="70"/>
</svg>`;
}

function render(svg: string, size: number): Buffer {
  return new Resvg(svg, { fitTo: { mode: "width", value: size } }).render().asPng();
}

/**
 * Renders the web app manifest's PNG icons from the SVG favicon into the build.
 * Chrome requires 192px and 512px raster icons to install the app,
 * and neither Chrome nor Firefox on Android reliably uses SVG manifest icons.
 */
export function appIcons(source: string): Plugin {
  return {
    name: "konkikai-app-icons",
    apply: "build",
    generateBundle() {
      const svg = readFileSync(source, "utf8");
      const icons: Record<string, Buffer> = {
        "icons/konkikai-192.png": render(svg, 192),
        "icons/konkikai-512.png": render(svg, 512),
        "icons/konkikai-maskable-512.png": render(maskable(svg), 512),
      };
      for (const [fileName, png] of Object.entries(icons)) {
        this.emitFile({ type: "asset", fileName, source: png });
      }
    },
  };
}
