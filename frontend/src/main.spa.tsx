/**
 * Client-only entry for Simulplay (Flask serves static dist/).
 * Avoids TanStack Start SSR/Nitro hydration which cannot run as a static shell.
 */
import { StrictMode, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { AppShell } from "@/components/player/app-shell";
import { AuthProvider } from "@/lib/auth/provider";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Toaster } from "@/components/ui/sonner";
import { startPlayerBackendSync } from "@/lib/player/store";
import "./styles.css";

function Root() {
  useEffect(() => {
    return startPlayerBackendSync();
  }, []);

  return (
    <AuthProvider>
      <TooltipProvider delayDuration={200}>
        <main>
          <AppShell />
        </main>
        <Toaster />
      </TooltipProvider>
    </AuthProvider>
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
