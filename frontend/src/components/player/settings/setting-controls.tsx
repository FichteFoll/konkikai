import { useEffect, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export function SettingsSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-6 space-y-3">
      <p className="text-xs font-medium tracking-widest text-muted-foreground uppercase">
        {title}
      </p>
      {children}
    </section>
  );
}

/** A setting card with a heading, a description and its controls. */
export function SettingCard({
  title,
  description,
  children,
}: {
  title: string;
  description: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="space-y-2 rounded-xl bg-secondary/60 px-3 py-3">
      <span className="block text-sm font-medium">{title}</span>
      <span className="block text-xs text-muted-foreground">{description}</span>
      {children}
    </div>
  );
}

/** A checkbox card; the whole card toggles. */
export function ToggleSetting({
  title,
  description,
  checked,
  disabled = false,
  onChange,
}: {
  title: string;
  description: ReactNode;
  checked: boolean;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label
      className={cn(
        "flex items-start justify-between gap-4 rounded-xl bg-secondary/60 px-3 py-3",
        disabled ? "opacity-70" : "cursor-pointer",
      )}
    >
      <span className="min-w-0">
        <span className="block text-sm font-medium">{title}</span>
        <span className="mt-0.5 block text-xs text-muted-foreground">{description}</span>
      </span>
      <input
        type="checkbox"
        className="mt-1 size-4 accent-[var(--playing)]"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
    </label>
  );
}

/**
 * A list of values edited one per line and saved together.
 * `save` resolves to the values the server stored, or to an error message.
 */
export function ListSetting({
  title,
  description,
  placeholder,
  className,
  saveLabel,
  savedMessage,
  failedMessage,
  load,
  save,
}: {
  title: string;
  description: ReactNode;
  placeholder?: string;
  className?: string;
  saveLabel: string;
  savedMessage: string;
  failedMessage: string;
  load: () => Promise<string[] | undefined>;
  save: (values: string[]) => Promise<string[] | { error: string }>;
}) {
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void load().then(
      (values) => {
        if (values) setDraft(values.join("\n"));
      },
      () => {},
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps -- loaded once when shown
  }, []);

  const submit = () => {
    const values = draft
      .split("\n")
      .map((s) => s.trim())
      .filter(Boolean);
    setBusy(true);
    void save(values)
      .then((res) => {
        if (Array.isArray(res)) {
          setDraft(res.join("\n"));
          toast.success(savedMessage);
        } else {
          toast.error(res.error);
        }
      })
      .catch(() => toast.error(failedMessage))
      .finally(() => setBusy(false));
  };

  return (
    <SettingCard title={title} description={description}>
      <textarea
        className={cn(
          "mt-1 w-full resize-y rounded-lg border border-border bg-background px-2.5 py-2 font-mono text-xs",
          className,
        )}
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        spellCheck={false}
        placeholder={placeholder}
      />
      <Button type="button" size="sm" variant="secondary" disabled={busy} onClick={submit}>
        {saveLabel}
      </Button>
    </SettingCard>
  );
}
