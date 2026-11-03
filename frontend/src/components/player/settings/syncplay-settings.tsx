import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  ListSetting,
  SettingCard,
  SettingsSection,
  ToggleSetting,
} from "@/components/player/settings/setting-controls";
import { playerctlApi } from "@/lib/player/api";

export function SyncplaySettings({
  autoplay,
  onAutoplay,
}: {
  /** Shared server setting — Syncplay room autoplay. */
  autoplay: boolean;
  onAutoplay: (value: boolean) => void;
}) {
  return (
    <SettingsSection title="Syncplay">
      <RoomSetting />
      <ToggleSetting
        title="Autoplay"
        description="Shared server setting. When on, the room can start playback with a single real viewer (the server counts as a second ready client)."
        checked={autoplay}
        onChange={onAutoplay}
      />
      <ListSetting
        title="Media directories"
        description="Paths written to syncplay.ini mediaSearchDirectories (one per line). File discovery uses basenames only."
        placeholder="/path/to/videos"
        className="min-h-[5.5rem]"
        saveLabel="Save directories"
        savedMessage="Media directories saved"
        failedMessage="Failed to save"
        load={async () => {
          const r = await playerctlApi.mediaDirectories();
          return r?.ok && Array.isArray(r.directories) ? r.directories : undefined;
        }}
        save={async (dirs) => {
          const r = await playerctlApi.setMediaDirectories(dirs);
          if (r?.ok && Array.isArray(r.directories)) return r.directories;
          return { error: r?.error || "Failed to save" };
        }}
      />
      <ListSetting
        title="Rooms"
        description="Room names for the local dropdown (one per line). Stored as roomList in syncplay.ini."
        className="min-h-[4rem]"
        saveLabel="Save rooms"
        savedMessage="Rooms saved"
        failedMessage="Failed to save rooms"
        load={async () => {
          const r = await playerctlApi.syncplayRooms();
          return Array.isArray(r?.rooms) ? r.rooms : undefined;
        }}
        save={async (rooms) => {
          const r = await playerctlApi.setSyncplayRooms(rooms);
          if (r?.ok && Array.isArray(r.rooms)) return r.rooms;
          return { error: "Failed to save rooms" };
        }}
      />
      <ListSetting
        title="Servers"
        description="host:port list (one per line). Uses publicServers in syncplay.ini. Active server is still server_data host/port."
        placeholder="syncplay.pl:8999"
        className="min-h-[4rem]"
        saveLabel="Save servers"
        savedMessage="Servers saved"
        failedMessage="Failed to save servers"
        load={async () => {
          const r = await playerctlApi.syncplayServers();
          return Array.isArray(r?.servers) ? r.servers : undefined;
        }}
        save={async (servers) => {
          const r = await playerctlApi.setSyncplayServers(servers);
          if (r?.ok && Array.isArray(r.servers)) return r.servers;
          return { error: "Failed to save servers" };
        }}
      />
      <SearchSettings />
    </SettingsSection>
  );
}

function RoomSetting() {
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    void playerctlApi.syncplayRoom().then(
      (r) => {
        if (r?.ok) {
          setDraft(r.room ?? "");
          setConnected(Boolean(r.connected));
        }
      },
      () => {},
    );
  }, []);

  const apply = () => {
    setBusy(true);
    void playerctlApi
      .setSyncplayRoom(draft.trim())
      .then((r) => {
        if (r?.ok) {
          setDraft(r.room ?? draft.trim());
          setConnected(Boolean(r.connected));
          toast.success(r.connected ? `Joined room ${r.room}` : "Left room (offline)");
        } else {
          toast.error(r?.error || "Failed to change room");
        }
      })
      .catch(() => toast.error("Failed to change room"))
      .finally(() => setBusy(false));
  };

  return (
    <SettingCard
      title="Room"
      description={
        "Empty = not connected. Changing room leaves the current one and joins the new name." +
        (connected ? " · Connected" : " · Offline")
      }
    >
      <div className="flex gap-2">
        <Input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="room name"
          className="font-mono text-sm"
          spellCheck={false}
        />
        <Button type="button" size="sm" variant="secondary" disabled={busy} onClick={apply}>
          Apply
        </Button>
      </div>
    </SettingCard>
  );
}

function SearchSettings() {
  const [ftpHost, setFtpHost] = useState("");
  const [ftpDownloadDir, setFtpDownloadDir] = useState("");
  const [rcloneRcAddr, setRcloneRcAddr] = useState("");
  const [searchScript, setSearchScript] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void playerctlApi.simulplaySettings().then(
      (r) => {
        if (!r) return;
        if (typeof r.ftpHost === "string") setFtpHost(r.ftpHost);
        if (typeof r.ftpDownloadDir === "string") setFtpDownloadDir(r.ftpDownloadDir);
        if (typeof r.rcloneRcAddr === "string") setRcloneRcAddr(r.rcloneRcAddr);
        if (typeof r.searchScript === "string") setSearchScript(r.searchScript);
      },
      () => {},
    );
  }, []);

  const save = () => {
    setBusy(true);
    void playerctlApi
      .setSimulplaySettings({ ftpHost, ftpDownloadDir, rcloneRcAddr, searchScript })
      .then(() => toast.success("Search settings saved"))
      .catch(() => toast.error("Failed to save"))
      .finally(() => setBusy(false));
  };

  return (
    <SettingCard
      title="Search / download"
      description="Stored in [simulplay] of syncplay.ini. External searchScript only (prints one path per line). No built-in FTP catalog."
    >
      <label className="block text-xs text-muted-foreground">FTP host</label>
      <Input
        value={ftpHost}
        onChange={(e) => setFtpHost(e.target.value)}
        className="font-mono text-xs"
      />
      <label className="block text-xs text-muted-foreground">Download directory</label>
      <Input
        value={ftpDownloadDir}
        onChange={(e) => setFtpDownloadDir(e.target.value)}
        className="font-mono text-xs"
      />
      <label className="block text-xs text-muted-foreground">rclone RC address</label>
      <Input
        value={rcloneRcAddr}
        onChange={(e) => setRcloneRcAddr(e.target.value)}
        className="font-mono text-xs"
        placeholder="127.0.0.1:5572"
      />
      <label className="block text-xs text-muted-foreground">Search script (name or path)</label>
      <Input
        value={searchScript}
        onChange={(e) => setSearchScript(e.target.value)}
        className="font-mono text-xs"
        placeholder="/path/to/search-script"
      />
      <Button type="button" size="sm" variant="secondary" disabled={busy} onClick={save}>
        Save search settings
      </Button>
    </SettingCard>
  );
}
