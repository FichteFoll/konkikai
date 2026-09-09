import { Toaster as Sonner, type ToasterProps } from "sonner";

/**
 * Transport bar height:
 *   border (1) + py-2.5 (20) + size-16 control (64) + pb-safe (max(1.5rem, safe-area))
 * Plus a small gap so the toast sits cleanly above the bar.
 */
const TOAST_BOTTOM =
  "calc(5.5rem + max(1.5rem, env(safe-area-inset-bottom, 0px)) + 0.75rem)";

export function Toaster(props: ToasterProps) {
  return (
    <Sonner
      theme="system"
      className="toaster group"
      position="bottom-center"
      offset={{ bottom: TOAST_BOTTOM }}
      mobileOffset={{ bottom: TOAST_BOTTOM }}
      gap={10}
      expand
      visibleToasts={5}
      toastOptions={{
        classNames: {
          toast:
            "group toast bg-card text-foreground shadow-[var(--shadow-border)] border-0",
          description: "text-muted-foreground",
          actionButton: "bg-primary text-primary-foreground",
          cancelButton: "bg-secondary text-secondary-foreground",
        },
      }}
      {...props}
    />
  );
}
