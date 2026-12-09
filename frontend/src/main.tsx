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
