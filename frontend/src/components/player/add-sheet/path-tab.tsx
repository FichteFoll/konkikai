import { useState } from "react";
import { ClipboardPaste } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { clipboardEntry } from "@/lib/player/clipboard-entry";

const PASTE_LABEL = "Paste from clipboard and add";

const canReadClipboard =
  typeof navigator !== "undefined" && typeof navigator.clipboard?.readText === "function";

async function readClipboard(): Promise<string | null> {
  try {
    return await navigator.clipboard.readText();
  } catch {
    toast.error("Could not read the clipboard");
    return null;
  }
}

/** Adds a typed filename, path or URL, or the clipboard's first line. */
export function PathTab({ onSubmit }: { onSubmit: (value: string) => void }) {
  const [value, setValue] = useState("");

  const pasteAndAdd = async () => {
    const text = await readClipboard();
    if (text === null) return;
    const entry = clipboardEntry(text);
    if (entry === null) {
      toast.error("Clipboard is empty");
      return;
    }
    onSubmit(entry);
  };

  return (
    <form
      className="flex gap-2 px-4 pt-3"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(value);
      }}
    >
      <Input
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder="Filename or URL…"
        autoComplete="off"
        autoCapitalize="off"
        spellCheck={false}
        className="font-mono text-sm"
      />
      <Button type="submit" className="shrink-0">
        Add
      </Button>
      {canReadClipboard && (
        <Button
          type="button"
          variant="secondary"
          size="icon"
          className="shrink-0"
          aria-label={PASTE_LABEL}
          title={PASTE_LABEL}
          onClick={pasteAndAdd}
        >
          <ClipboardPaste />
        </Button>
      )}
    </form>
  );
}
