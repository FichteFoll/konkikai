import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SettingCard } from "@/components/player/settings/setting-controls";
import { playerctlApi } from "@/lib/player/api";
import { usePlayerStore } from "@/lib/player/store";

/** When playback updates the AniList progress; shared by every device. */
export function AnilistProgressSettings() {
  // The switch stops updates for every account; LAN users switch only their own, with the AniList pill.
  const isLocal = usePlayerStore((s) => s.isLocal);
  const [sync, setSync] = useState(true);
  const [positionPercent, setPositionPercent] = useState("");
  const [playedPercent, setPlayedPercent] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void playerctlApi.simulplaySettings().then(
      (r) => {
        if (!r) return;
        if (typeof r.anilistSync === "string") {
          setSync(!["0", "false", "no", "off"].includes(r.anilistSync.trim().toLowerCase()));
        }
        if (typeof r.anilistPositionPercent === "string")
          setPositionPercent(r.anilistPositionPercent);
        if (typeof r.anilistPlayedPercent === "string") setPlayedPercent(r.anilistPlayedPercent);
      },
      () => {},
    );
  }, []);

  const save = () => {
    setBusy(true);
    void playerctlApi
      .setSimulplaySettings({
        ...(isLocal ? { anilistSync: sync ? "1" : "0" } : {}),
        anilistPositionPercent: positionPercent,
        anilistPlayedPercent: playedPercent,
      })
      .then((r) => {
        if (r.ok) toast.success("AniList settings saved");
        else toast.error(r.error);
      })
      .finally(() => setBusy(false));
  };

  return (
    <SettingCard
      title="Watching progress"
      description="Stored in [simulplay] of syncplay.ini and applies to every device."
    >
      {isLocal ? (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={sync} onChange={(e) => setSync(e.target.checked)} />
          Update watching progress
        </label>
      ) : null}
      <label className="block text-xs text-muted-foreground">
        Update once position reaches (% of length)
      </label>
      <Input
        type="number"
        min={1}
        max={100}
        value={positionPercent}
        onChange={(e) => setPositionPercent(e.target.value)}
        className="font-mono text-xs"
        placeholder="50"
      />
      <label className="block text-xs text-muted-foreground">
        Update after playing at least (% of length)
      </label>
      <Input
        type="number"
        min={1}
        max={100}
        value={playedPercent}
        onChange={(e) => setPlayedPercent(e.target.value)}
        className="font-mono text-xs"
        placeholder="25"
      />
      <Button type="button" size="sm" variant="secondary" disabled={busy} onClick={save}>
        Save AniList settings
      </Button>
    </SettingCard>
  );
}
