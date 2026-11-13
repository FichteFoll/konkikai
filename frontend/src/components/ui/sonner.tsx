import { Toaster as Sonner, type ToasterProps } from "sonner";

/**
 * Below the app shell's top bar with the downloads button; the stack grows downward.
 * Mirrors its layout: `pt-safe` padding, then a header as tall as its `size-11` icon buttons.
 */
const TOAST_TOP = "calc(max(1rem, env(safe-area-inset-top, 0px)) + 2.75rem + 0.5rem)";

export function Toaster(props: ToasterProps) {
  return (
    <Sonner
      theme="system"
      className="toaster group pointer-events-none"
      position="top-center"
      offset={{ top: TOAST_TOP }}
      mobileOffset={{ top: TOAST_TOP }}
      gap={10}
      expand={false}
      visibleToasts={5}
      toastOptions={{
        classNames: {
          toast:
            "group toast pointer-events-auto bg-card text-foreground shadow-[var(--shadow-border)] border-0",
          description: "text-muted-foreground",
          actionButton: "bg-primary text-primary-foreground",
          cancelButton: "bg-secondary text-secondary-foreground",
        },
      }}
      {...props}
    />
  );
}
