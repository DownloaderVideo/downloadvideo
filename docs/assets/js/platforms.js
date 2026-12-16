/** Domínios conhecidos e detecção de plataforma. O backend valida novamente. */
import { CONFIG } from './config.js';

const ALL = {
  youtube: { label: 'YouTube', hosts: ['youtube.com', 'youtu.be'] },
  facebook: { label: 'Facebook', hosts: ['facebook.com', 'fb.watch'] },
  instagram: { label: 'Instagram', hosts: ['instagram.com'] },
  twitch: { label: 'Twitch', hosts: ['twitch.tv'] },
};

export const PLATFORMS = Object.fromEntries(
  Object.entries(ALL).filter(([key]) => CONFIG.platforms.includes(key)),
);

export function platformNames() {
  const names = Object.values(PLATFORMS).map((p) => p.label);
  return names.length > 1 ? `${names.slice(0, -1).join(', ')} ou ${names.at(-1)}` : names.join('');
}

export function detectPlatform(rawUrl) {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol !== 'https:') return null;
    const host = parsed.hostname.toLowerCase().replace(/^www\./, '');
    return Object.entries(PLATFORMS).find(([, value]) =>
      value.hosts.some((domain) => host === domain || host.endsWith(`.${domain}`)),
    )?.[0] ?? null;
  } catch {
    return null;
  }
}
