import { SettingsSection, ToggleSetting } from "@/components/player/settings/setting-controls";
import { isWakeLockSupported } from "@/lib/player/use-wake-lock";

export function PowerSettings({
  keepAwake,
  mediaSessionEnabled,
  mediaSessionReady,
  onKeepAwake,
  onMediaSessionEnabled,
}: {
  keepAwake: boolean;
  mediaSessionEnabled: boolean;
  mediaSessionReady: boolean;
  onKeepAwake: (value: boolean) => void;
  onMediaSessionEnabled: (value: boolean) => void;
}) {
  const wakeOk = isWakeLockSupported();
  const secure = typeof window !== "undefined" ? window.isSecureContext : false;

  return (
    <SettingsSection title="Power">
      <ToggleSetting
        title="Lock-screen media controls"
        description={
          "Plays a near-silent audio loop so the OS shows media keys. Uses a little extra battery — turn off when you do not need them." +
          (mediaSessionEnabled && mediaSessionReady
            ? " · Active"
            : mediaSessionEnabled
              ? " · Waiting for a tap to start"
              : "")
        }
        checked={mediaSessionEnabled}
        onChange={onMediaSessionEnabled}
      />
      <ToggleSetting
        title="Keep screen awake"
        description={
          wakeOk
            ? "Uses the Screen Wake Lock API while this page is visible."
            : secure
              ? "Wake Lock is not available in this browser."
              : "Requires HTTPS (or localhost). Plain http://LAN-IP is not a secure context — use a cert or open via localhost."
        }
        checked={keepAwake}
        disabled={!wakeOk}
        onChange={onKeepAwake}
      />
    </SettingsSection>
  );
}
