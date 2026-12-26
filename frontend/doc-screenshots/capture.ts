/**
 * Captures the documentation screenshots into `docs/images/`,
 * and the light and dark shots they consist of into the untracked `frontend/screenshots/`.
 *
 * Starts two mock backends (host and remote listener), opens each view in the
 * system's headless Chromium in light mode, switches the same page to dark mode,
 * and combines both shots into one image split along the diagonal from the
 * top-right to the bottom-left corner: light top-left, dark bottom-right.
 * The composite is drawn on a canvas in the same browser,
 * so that no image library is needed.
 *
 * Run with `npm run screenshots` after `npm run build`, or `mise run screenshots`.
 */
import { constants } from "node:fs";
import { access, mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium, type Browser, type Page } from "playwright-core";
import { FIXED_TIME } from "./fixtures.ts";
import { startMockServer, type MockServer } from "./mock-server.ts";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const DOCS_DIR = path.resolve(HERE, "../../docs/images");
/** Ignored by git: only the composites are used in the docs. */
const SHOTS_DIR = path.resolve(HERE, "../screenshots");

const BROWSER_NAMES = ["chromium", "chromium-browser", "google-chrome", "google-chrome-stable"];

/** Time for late requests (AniList lookups are debounced) and images to settle. */
const SETTLE_MS = 1500;
const TIMEOUT_MS = 20_000;

type View = {
  name: string;
  local: boolean;
  width: number;
  height: number;
  scale: number;
  /** Selectors that must all match before the shot. */
  ready: string[];
};

const VIEWS: View[] = [
  {
    name: "host",
    local: true,
    width: 1440,
    height: 900,
    scale: 1,
    ready: ["li[data-playlist-index]"],
  },
  {
    name: "remote-wide",
    local: false,
    width: 1280,
    height: 800,
    scale: 1,
    ready: ["li[data-playlist-index]", "h1"],
  },
  {
    name: "remote-phone",
    local: false,
    width: 390,
    height: 844,
    scale: 2,
    ready: ["h1"],
  },
];

async function isExecutable(file: string): Promise<boolean> {
  try {
    await access(file, constants.X_OK);
    return true;
  } catch {
    return false;
  }
}

/** `CHROMIUM` if set, else the first known Chromium build on `PATH`. */
async function findChromium(): Promise<string> {
  const configured = process.env.CHROMIUM;
  if (configured) return configured;
  const dirs = (process.env.PATH ?? "").split(path.delimiter).filter(Boolean);
  for (const name of BROWSER_NAMES) {
    for (const dir of dirs) {
      const candidate = path.join(dir, name);
      if (await isExecutable(candidate)) return candidate;
    }
  }
  throw new Error(
    `No Chromium found on PATH (tried ${BROWSER_NAMES.join(", ")}); set CHROMIUM to its executable.`,
  );
}

/** Waits for the view's content, the AniList lookups, fonts and images. */
async function waitForContent(page: Page, view: View): Promise<void> {
  for (const selector of view.ready) {
    await page.locator(selector).first().waitFor({ state: "visible", timeout: TIMEOUT_MS });
  }
  await page.waitForTimeout(SETTLE_MS);
  await page.evaluate(async () => {
    await document.fonts.ready;
    await Promise.all(
      Array.from(document.images, (img) => (img.complete ? null : img.decode().catch(() => null))),
    );
  });
}

/** Dark is the default style; `applyTheme` in `use-theme.ts` toggles the `light` class. */
async function waitForScheme(page: Page, dark: boolean): Promise<void> {
  await page.waitForFunction(
    (wantLight) => document.documentElement.classList.contains("light") === wantLight,
    !dark,
    { timeout: TIMEOUT_MS },
  );
  // Reduced motion does not stop the colour transitions the theme switch starts.
  await page.evaluate(async () => {
    const transitions = document.getAnimations().filter((a) => a instanceof CSSTransition);
    await Promise.all(transitions.map((a) => a.finished.catch(() => null)));
    // Endless ones (pulsing dots, spinners) are stopped at their start,
    // so that every run and both colour schemes show the same frame.
    for (const a of document.getAnimations()) {
      if (a instanceof CSSAnimation) {
        a.pause();
        a.currentTime = 0;
      }
    }
    await new Promise((resolve) => requestAnimationFrame(() => resolve(null)));
  });
}

/** Light shot top-left, dark shot bottom-right of the top-right to bottom-left diagonal. */
async function composite(browser: Browser, light: Buffer, dark: Buffer): Promise<Buffer> {
  const page = await browser.newPage();
  try {
    const dataUrl = await page.evaluate(
      async ([lightUrl, darkUrl]) => {
        const load = async (src: string) => {
          const img = new Image();
          img.src = src;
          await img.decode();
          return img;
        };
        const [lightImg, darkImg] = await Promise.all([load(lightUrl), load(darkUrl)]);
        const { naturalWidth: w, naturalHeight: h } = lightImg;
        const canvas = document.createElement("canvas");
        canvas.width = w;
        canvas.height = h;
        const ctx = canvas.getContext("2d");
        if (!ctx) throw new Error("no 2d canvas context");
        ctx.drawImage(lightImg, 0, 0);
        ctx.beginPath();
        ctx.moveTo(w, 0);
        ctx.lineTo(w, h);
        ctx.lineTo(0, h);
        ctx.closePath();
        ctx.clip();
        ctx.drawImage(darkImg, 0, 0);
        // Chromium encodes WebP losslessly at quality 1.
        const url = canvas.toDataURL("image/webp", 1);
        // Browsers without a WebP encoder silently fall back to PNG.
        if (!url.startsWith("data:image/webp")) throw new Error("no WebP encoder in this browser");
        return url;
      },
      [
        `data:image/png;base64,${light.toString("base64")}`,
        `data:image/png;base64,${dark.toString("base64")}`,
      ],
    );
    return Buffer.from(dataUrl.slice(dataUrl.indexOf(",") + 1), "base64");
  } finally {
    await page.close();
  }
}

async function captureView(browser: Browser, server: MockServer, view: View): Promise<string[]> {
  const context = await browser.newContext({
    viewport: { width: view.width, height: view.height },
    deviceScaleFactor: view.scale,
    isMobile: view.scale > 1,
    hasTouch: view.scale > 1,
    colorScheme: "light",
    reducedMotion: "reduce",
    locale: "en-US",
    timezoneId: "UTC",
  });
  try {
    const page = await context.newPage();
    // Only `Date` is frozen: faked timers would stall the event stream and the polls.
    await page.clock.setFixedTime(FIXED_TIME);
    await page.goto(server.url);
    await waitForContent(page, view);
    await waitForScheme(page, false);
    const light = await page.screenshot();
    await page.emulateMedia({ colorScheme: "dark" });
    await waitForScheme(page, true);
    const dark = await page.screenshot();

    const files: [string, Buffer][] = [
      [path.join(SHOTS_DIR, `${view.name}-light.png`), light],
      [path.join(SHOTS_DIR, `${view.name}-dark.png`), dark],
      [path.join(DOCS_DIR, `${view.name}.webp`), await composite(browser, light, dark)],
    ];
    const written: string[] = [];
    for (const [file, data] of files) {
      await writeFile(file, data);
      written.push(file);
    }
    return written;
  } finally {
    await context.close();
  }
}

async function main(): Promise<void> {
  const executablePath = await findChromium();
  await mkdir(DOCS_DIR, { recursive: true });
  await mkdir(SHOTS_DIR, { recursive: true });
  const servers = { host: await startMockServer(true), remote: await startMockServer(false) };
  let browser: Browser | undefined;
  try {
    browser = await chromium.launch({ executablePath, headless: true });
    for (const view of VIEWS) {
      const written = await captureView(browser, view.local ? servers.host : servers.remote, view);
      for (const file of written) console.log(path.relative(process.cwd(), file));
    }
  } finally {
    await browser?.close();
    await Promise.all([servers.host.close(), servers.remote.close()]);
  }
}

main().catch((err: unknown) => {
  console.error(err);
  process.exit(1);
});
