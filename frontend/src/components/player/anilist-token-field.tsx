import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

/** The access token step of the AniList login, shown after the AniList page was opened. */
export function AnilistTokenField({
  value,
  busy,
  onChange,
  onSubmit,
}: {
  value: string;
  busy: boolean;
  onChange: (value: string) => void;
  onSubmit: () => void;
}) {
  return (
    <div className="flex gap-2">
      <Input
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="Access token (eyJ...)"
        aria-label="AniList access token"
        autoComplete="off"
        className="min-w-0 flex-1 font-mono text-sm"
        onKeyDown={(e) => {
          if (e.key === "Enter") onSubmit();
        }}
      />
      <Button
        type="button"
        className="shrink-0"
        disabled={busy || !value.trim()}
        onClick={onSubmit}
      >
        Confirm
      </Button>
    </div>
  );
}
