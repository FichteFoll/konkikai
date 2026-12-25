import { useEffect, useState } from "react";
import { toast } from "sonner";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  CommitInput,
  CommitTextarea,
  PercentInput,
  SettingRow,
  ToggleRow,
} from "@/components/player/settings/setting-controls";
import { konkikaiApi, type TrustedDomains as TrustSettings } from "@/lib/player/api";
import { parsePercentField } from "@/lib/player/percent-field";
import { formatRoomAddress, type RecentRoom } from "@/lib/player/room-address";
import { useSubplaylistStore } from "@/lib/player/subplaylist-store";
import { importSyncplaySettings, SYNCPLAY_SETTINGS_IMPORTED } from "@/lib/player/syncplay-import";
import { saveTrustedDomains, TRUSTED_DOMAINS_CHANGED } from "@/lib/player/trusted-domains";

/** Settings of the Syncplay room, shared by everyone using this konkikai; host only. */
export function RoomTab() {
  /** Bumped after a Syncplay import, from here or the first-run prompt, so mount-once fields refetch. */
  const [settingsEpoch, setSettingsEpoch] = useState(0);

  useEffect(() => {
    const bump = () => setSettingsEpoch((n) => n + 1);
    window.addEventListener(SYNCPLAY_SETTINGS_IMPORTED, bump);
    return () => window.removeEventListener(SYNCPLAY_SETTINGS_IMPORTED, bump);
  }, []);

  return (
    <>
      <SyncplayName key={`name-${settingsEpoch}`} />
      <RecentRooms key={`rooms-${settingsEpoch}`} />
      <SubplaylistsGroup />
      <TrustedDomains key={`trust-${settingsEpoch}`} />
      <ImportFromSyncplay />
    </>
  );
}

/** Display name this client joins Syncplay rooms as. */
function SyncplayName() {
  const [name, setName] = useState<string>();

  useEffect(() => {
    void konkikaiApi.syncplayName().then(
      (r) => setName(r.name ?? r.configured ?? ""),
      () => {},
    );
  }, []);

  return (
    <SettingRow
      label="Username"
      hint="How others see you in the room. Takes effect on the next join or reconnect."
    >
      <CommitInput
        value={name}
        placeholder="Anonymous"
        save={async (value) => {
          const r = await konkikaiApi.setSyncplayName(value);
          if (!r.ok) return r;
          setName(r.name);
          return { ok: true, value: r.name };
        }}
      />
    </SettingRow>
  );
}

/** The host's recent server/room pairs, as offered by the join control. */
function RecentRooms() {
  const [rooms, setRooms] = useState<RecentRoom[]>();

  useEffect(() => {
    void konkikaiApi.syncplayRecentRooms().then(
      (r) => setRooms(r.rooms ?? []),
      () => {},
    );
  }, []);

  const remove = (index: number) => {
    if (!rooms) return;
    const previous = rooms;
    const remaining = rooms.filter((_, i) => i !== index);
    setRooms(remaining);
    void konkikaiApi.setSyncplayRecentRooms(remaining).then(
      (r) => {
        if (r.ok) return;
        setRooms(previous);
        toast.error(r.error);
      },
      () => setRooms(previous),
    );
  };

  return (
    <SettingRow
      label="Recent rooms"
      hint="Offered by the join control. Joining a room adds it."
      stacked
    >
      {rooms?.length === 0 && (
        <p className="text-sm text-muted-foreground">Rooms you join appear here.</p>
      )}
      {rooms?.length ? (
        // One bordered list with a divider per row: separate from the static text, unlike a field.
        <ul className="divide-y divide-border overflow-hidden rounded-lg border border-border">
          {rooms.map((pair, index) => {
            const address = formatRoomAddress(pair);
            return (
              <li
                key={`${pair.server}/${pair.room}`}
                className="flex h-9 items-center gap-2 pl-3 pr-1 hover:bg-secondary/60"
              >
                <span className="min-w-0 flex-1 truncate font-mono text-sm" title={address}>
                  {address}
                </span>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  className="size-7 text-muted-foreground hover:bg-background hover:text-foreground"
                  aria-label={`Remove ${address}`}
                  onClick={() => remove(index)}
                >
                  <X className="size-4" />
                </Button>
              </li>
            );
          })}
        </ul>
      ) : null}
    </SettingRow>
  );
}

type PlayedRuleKey = "positionPercent" | "playedPercent";

const PLAYED_RULE_DEFAULTS: Record<PlayedRuleKey, number> = {
  positionPercent: 50,
  playedPercent: 25,
};

/** The played rule shared by every konkikai in the room; shown once the room's metadata exists. */
function SubplaylistsGroup() {
  const snapshot = useSubplaylistStore((s) => s.snapshot);
  const [errorContainer, setErrorContainer] = useState<HTMLDivElement | null>(null);
  if (snapshot.state !== "ready" || !snapshot.hasMetadata) return null;

  // The other value is sent unchanged; an empty field sends its default.
  const save = async (key: PlayedRuleKey, raw: string) => {
    const parsed = parsePercentField(raw);
    if (!parsed.ok) return parsed;
    const rule = {
      ...snapshot.playedRule,
      [key]: parsed.value ? Number(parsed.value) : PLAYED_RULE_DEFAULTS[key],
    };
    const r = await konkikaiApi.subplaylistAction({
      action: "played_rule",
      position_percent: rule.positionPercent,
      played_percent: rule.playedPercent,
    });
    if (r.ok) return { ok: true as const, value: parsed.value };
    return {
      ok: false as const,
      error: r.error === "invalid_value" ? "Enter a whole number from 1 to 100" : r.error,
    };
  };

  const value = (key: PlayedRuleKey) => String(snapshot.playedRule[key]);

  return (
    <SettingRow
      label="Sub-playlists"
      hint={`Applies to room ${snapshot.room} and every konkikai in it`}
      stacked
    >
      <div className="flex flex-col gap-2 text-sm">
        <div className="flex items-center justify-between gap-3">
          <span>Percentage of the length that marks an entry played</span>
          <PercentInput
            label="Percentage of the length that marks an entry played"
            placeholder="50"
            value={value("positionPercent")}
            save={(v) => save("positionPercent", v)}
            errorContainer={errorContainer}
          />
        </div>
        <div className="flex items-center justify-between gap-3">
          <span>Percentage of the length that must have been played</span>
          <PercentInput
            label="Percentage of the length that must have been played"
            placeholder="25"
            value={value("playedPercent")}
            save={(v) => save("playedPercent", v)}
            errorContainer={errorContainer}
          />
        </div>
        <div ref={setErrorContainer} />
      </div>
    </SettingRow>
  );
}

/** Syncplay's trusted domains: URLs this client opens when the room switches to them. */
function TrustedDomains() {
  const [settings, setSettings] = useState<TrustSettings>();

  useEffect(() => {
    const load = () =>
      void konkikaiApi.trustedDomains().then(
        (r) => setSettings({ only_trusted: r.only_trusted, domains: r.domains }),
        () => {},
      );
    load();
    // The playlist menu can trust a domain while the settings are open.
    window.addEventListener(TRUSTED_DOMAINS_CHANGED, load);
    return () => window.removeEventListener(TRUSTED_DOMAINS_CHANGED, load);
  }, []);

  const toggle = (only_trusted: boolean) => {
    if (!settings) return;
    const previous = settings;
    setSettings({ ...settings, only_trusted });
    void saveTrustedDomains({ ...settings, only_trusted }).then(
      (r) => {
        if (r.ok) return;
        setSettings(previous);
        toast.error(r.error);
      },
      () => setSettings(previous),
    );
  };

  return (
    <>
      <ToggleRow
        label="Only switch to trusted domains"
        hint="When the room switches to a URL elsewhere, it is not opened. Picking it in the playlist still opens it."
        checked={settings?.only_trusted ?? true}
        disabled={!settings}
        onChange={toggle}
      />
      <SettingRow
        label="Trusted domains"
        hint={
          <>
            One per line, as in Syncplay. A <code>www.</code> prefix is implied, <code>*</code>{" "}
            stands for one subdomain level, and <code>domain/path</code> limits it to that path.
          </>
        }
      >
        <CommitTextarea
          value={settings?.domains}
          placeholder="youtube.com"
          save={async (domains) => {
            const r = await saveTrustedDomains({
              only_trusted: settings?.only_trusted ?? true,
              domains,
            });
            return r.ok ? { ok: true, value: r.domains } : r;
          }}
        />
      </SettingRow>
    </>
  );
}

/** Merges Syncplay's settings from syncplay.ini into konkikai's config.toml. */
function ImportFromSyncplay() {
  const [busy, setBusy] = useState(false);

  const run = async () => {
    setBusy(true);
    try {
      await importSyncplaySettings();
    } finally {
      setBusy(false);
    }
  };

  return (
    <SettingRow
      label="Import from Syncplay"
      hint="Copies server, name, room, trusted domains, media folders and the mpv path from syncplay.ini. Other settings stay."
    >
      <Button type="button" variant="secondary" disabled={busy} onClick={() => void run()}>
        {busy ? "Importing…" : "Import"}
      </Button>
    </SettingRow>
  );
}
