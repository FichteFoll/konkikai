import { playerctlApi, type SaveResult, type TrustedDomains } from "./api";

/** Dispatched on `window` after this client changed the trusted domains. */
export const TRUSTED_DOMAINS_CHANGED = "simulplay-trusted-domains";

/** Syncplay's `getDomainFromURL`: the hostname without a leading `www.`. */
export function domainOf(url: string): string | null {
  try {
    return new URL(url).hostname.replace(/^www\./i, "") || null;
  } catch {
    return null;
  }
}

export async function saveTrustedDomains(
  settings: TrustedDomains,
): Promise<SaveResult<TrustedDomains>> {
  const result = await playerctlApi.setTrustedDomains(settings);
  if (result.ok) window.dispatchEvent(new Event(TRUSTED_DOMAINS_CHANGED));
  return result;
}

/** Add `domain` to the trusted domains, as Syncplay's "Add as trusted domain". */
export async function trustDomain(domain: string): Promise<SaveResult<TrustedDomains>> {
  const current = await playerctlApi.trustedDomains();
  const { only_trusted, domains } = current;
  if (domains.includes(domain)) return { ok: true, only_trusted, domains };
  return saveTrustedDomains({ only_trusted, domains: [...domains, domain] });
}
