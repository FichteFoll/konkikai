import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { AppShell } from "@/components/player/app-shell";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Toaster } from "@/components/ui/sonner";
import "./styles.css";

function Root() {
  return (
    <TooltipProvider delayDuration={200}>
      <main>
        <AppShell />
      </main>
      <Toaster />
    </TooltipProvider>
  );
}

const el = document.getElementById("root");
if (!el) {
  throw new Error("Simulplay: #root missing from index.html");
}

createRoot(el).render(
  <StrictMode>
    <Root />
  </StrictMode>,
);
