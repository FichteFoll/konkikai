import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { AppShell } from "@/components/player/app-shell";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Toaster } from "@/components/ui/sonner";
import { faviconHref } from "@/lib/player/season";
// Only the latin subsets are bundled, to keep the package small.
// Japanese titles and kanji file names fall back to the system font;
// bundling the Japanese subsets is a possible follow-up.
// The subset files declare no unicode-range, so the face declared last is tried first:
// latin-ext comes before latin so that plain text never depends on glyph fallback.
import "@fontsource/zen-kaku-gothic-new/latin-ext-400.css";
import "@fontsource/zen-kaku-gothic-new/latin-ext-500.css";
import "@fontsource/zen-kaku-gothic-new/latin-ext-700.css";
import "@fontsource/zen-kaku-gothic-new/latin-ext-900.css";
import "@fontsource/zen-kaku-gothic-new/latin-400.css";
import "@fontsource/zen-kaku-gothic-new/latin-500.css";
import "@fontsource/zen-kaku-gothic-new/latin-700.css";
import "@fontsource/zen-kaku-gothic-new/latin-900.css";
import "@fontsource/ibm-plex-mono/latin-ext-400.css";
import "@fontsource/ibm-plex-mono/latin-ext-500.css";
import "@fontsource/ibm-plex-mono/latin-ext-600.css";
import "@fontsource/ibm-plex-mono/latin-400.css";
import "@fontsource/ibm-plex-mono/latin-500.css";
import "@fontsource/ibm-plex-mono/latin-600.css";
import "./styles.css";

const el = document.getElementById("root");
if (!el) {
  throw new Error("konkikai: #root missing from index.html");
}

// Touch capability of the device, not of the current pointer. A stylus on a phone
// can make (pointer: fine) match and would hide the playlist … buttons under the
// old mouse-only media query even though fingers (and no reliable right-click) remain.
if (navigator.maxTouchPoints > 0) {
  document.documentElement.classList.add("has-touch");
}

document
  .querySelector<HTMLLinkElement>("link[rel=icon]")
  ?.setAttribute("href", faviconHref(new Date()));

createRoot(el).render(
  <StrictMode>
    <TooltipProvider delayDuration={200}>
      <main>
        <AppShell />
      </main>
      <Toaster />
    </TooltipProvider>
  </StrictMode>,
);
