import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/player/confirm-dialog";
import {
  CommitInput,
  CommitTextarea,
  SettingRow,
  ToggleRow,
} from "@/components/player/settings/setting-controls";
import { RoomJoinControl } from "@/components/player/room-join-control";
import { konkikaiApi, type TrustedDomains as TrustSettings } from "@/lib/player/api";
import { usePlayerStore } from "@/lib/player/store";
import { saveTrustedDomains, TRUSTED_DOMAINS_CHANGED } from "@/lib/player/trusted-domains";

export type RoomTabProps = {
  /** Shared server setting: Syncplay room autoplay. */
  autoplay: boolean;
  onAutoplay: (value: boolean) => void;
};

/** Settings of the Syncplay room, shared by everyone using this konkikai. */
export function RoomTab({ autoplay, onAutoplay }: RoomTabProps) {
  const isLocal = usePlayerStore((s) => s.isLocal);
  /** Bumped after a successful Syncplay import so mount-once fields refetch. */
  const [settingsEpoch, setSettingsEpoch] = useState(0);

  const autoplayRow = (
    <ToggleRow
      label="Autoplay when ready"
      hint="Starts playback once everyone in the room is ready, also when you watch alone."
      checked={autoplay}
      onChange={onAutoplay}
    />
  );

  if (!isLocal) {
    return (
      <>
        <div className="py-3">
          <RoomJoinControl />
        </div>
        {autoplayRow}
      </>
    );
  }
  return (
    <>
      {autoplayRow}
      <SyncplayName key={`name-${settingsEpoch}`} />
      <ActiveServer key={`server-${settingsEpoch}`} />
      <SavedLists key={`lists-${settingsEpoch}`} />
      <TrustedDomains key={`trust-${settingsEpoch}`} />
      <ImportFromSyncplay onImported={() => setSettingsEpoch((n) => n + 1)} />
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

/** The server and room the host is connected to, read-only. */
function ActiveServer() {
  const [text, setText] = useState<string>();

  useEffect(() => {
    void konkikaiApi.syncplayRoom().then(
      (r) => setText(r.connected && r.server ? `${r.server} \u00b7 ${r.room}` : "Offline"),
      () => setText("Offline"),
    );
  }, []);

  return (
    <SettingRow label="Active server">
      <span className="font-mono text-sm text-muted-foreground">{text ?? "..."}</span>
    </SettingRow>
  );
}

/** The host's saved rooms and servers, loaded from the raw `saved` lists. */
function SavedLists() {
  const [rooms, setRooms] = useState<string[]>();
  const [servers, setServers] = useState<string[]>();

  useEffect(() => {
    void konkikaiApi.syncplayRooms().then(
      (r) => setRooms(r?.saved),
      () => {},
    );
    void konkikaiApi.syncplayServers().then(
      (r) => setServers(r?.saved),
      () => {},
    );
  }, []);

  return (
    <>
      <SettingRow label="Saved rooms" hint="Offered when joining a room. One per line.">
        <CommitTextarea
          value={rooms}
          save={async (values) => {
            const r = await konkikaiApi.setSyncplayRooms(values);
            // The response merges the active room into `rooms`; showing it would save that room too.
            return r.ok ? { ok: true, value: values } : r;
          }}
        />
      </SettingRow>
      <SettingRow
        label="Saved servers"
        hint={
          <>
            Offered when joining a server. One <code>host:port</code> per line.
          </>
        }
      >
        <CommitTextarea
          value={servers}
          placeholder="syncplay.pl:8999"
          save={async (values) => {
            const r = await konkikaiApi.setSyncplayServers(values);
            return r.ok ? { ok: true, value: r.servers } : r;
          }}
        />
      </SettingRow>
    </>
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

/** One-shot import of Syncplay's ini into konkikai's config.toml. */
function ImportFromSyncplay({ onImported }: { onImported: () => void }) {
  const [busy, setBusy] = useState(false);
  const [confirmForce, setConfirmForce] = useState(false);

  const run = async (force: boolean) => {
    setBusy(true);
    try {
      const r = await konkikaiApi.importSyncplay({ force });
      if (r.ok) {
        onImported();
        const who = r.name ? ` as ${r.name}` : "";
        const bak = r.backup ? ` Previous config saved to ${r.backup}.` : "";
        toast.success(
          `Imported Syncplay settings${who}. Room and username apply on the next join or reconnect.${bak}`,
        );
        return;
      }
      if (r.exists && !force) {
        setConfirmForce(true);
        return;
      }
      toast.error(r.error || "Import failed");
    } catch {
      toast.error("Import failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <SettingRow
        label="Import from Syncplay"
        hint="Reads the official syncplay.ini (name, room, servers, media folders, trusted domains) into konkikai's config. Same mapping as konkikai import-syncplay."
      >
        <Button
          type="button"
          variant="secondary"
          disabled={busy}
          onClick={() => void run(false)}
        >
          {busy ? "Importing…" : "Import"}
        </Button>
      </SettingRow>
      {confirmForce ? (
        <ConfirmDialog
          title="Replace existing config?"
          message="konkikai already has a config.toml. Importing replaces the whole file with values from Syncplay (name, room, servers, media folders, trusted domains). Other settings such as mpv args are not in the ini and will be lost. A timestamped config.toml.*.bak copy is written first."
          confirmLabel="Replace"
          onConfirm={() => {
            setConfirmForce(false);
            void run(true);
          }}
          onClose={() => setConfirmForce(false)}
        />
      ) : null}
    </>
  );
}
