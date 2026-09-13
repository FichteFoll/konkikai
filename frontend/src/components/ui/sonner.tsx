import { Toaster as Sonner, type ToasterProps } from "sonner";

/** Clear of notches / status bars; stack grows downward from the top. */
const TOAST_TOP = "calc(0.75rem + env(safe-area-inset-top, 0px))";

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
