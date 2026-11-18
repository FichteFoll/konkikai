/** True when Settings → Library has a non-empty SFTP host. */
export function isFtpHostConfigured(host: string | undefined | null): boolean {
  return Boolean((host || "").trim());
}
