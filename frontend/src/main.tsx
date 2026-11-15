// Must stay the first import: it moves legacy localStorage keys before any
// module (e.g. store.ts) reads storage at import time.
// It is listed in `sideEffects` of package.json; without that entry the
// production build drops this side-effect-only import.
import "./migrate-legacy-storage";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { AppShell } from "@/components/player/app-shell";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Toaster } from "@/components/ui/sonner";
import { faviconHref } from "@/lib/player/season";
import "./styles.css";

const el = document.getElementById("root");
if (!el) {
  throw new Error("konkikai: #root missing from index.html");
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
