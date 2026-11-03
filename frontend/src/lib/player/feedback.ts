import { toast } from "sonner";

/** Haptic tick on devices that support it; a no-op elsewhere. */
export function vibrate(ms: number) {
  if (typeof navigator !== "undefined" && "vibrate" in navigator) navigator.vibrate(ms);
}

export async function copyToClipboard(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    toast("Copied to clipboard");
    vibrate(10);
  } catch {
    toast.error("Could not copy");
  }
}
