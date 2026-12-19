import type { IconName } from '../components/Icon';
import { KIND_LABELS } from './ticketSources';

export interface PaletteColor {
  hex: string;
  label: string;
}

/** 12 balanced colors designed to stay legible with color-mix() in both light and dark themes. */
export const SOURCE_COLOR_PALETTE: readonly PaletteColor[] = [
  { hex: '#2563eb', label: 'Bleu' },
  { hex: '#0891b2', label: 'Cyan' },
  { hex: '#059669', label: 'Émeraude' },
  { hex: '#16a34a', label: 'Vert' },
  { hex: '#65a30d', label: 'Olive' },
  { hex: '#d97706', label: 'Ambre' },
  { hex: '#ea580c', label: 'Orange' },
  { hex: '#dc2626', label: 'Rouge' },
  { hex: '#db2777', label: 'Rose' },
  { hex: '#9333ea', label: 'Violet' },
  { hex: '#4f46e5', label: 'Indigo' },
  { hex: '#475569', label: 'Ardoise' },
] as const;

export const HEX_COLOR_RE = /^#[0-9a-fA-F]{6}$/;

/** Returns lowercase #rrggbb when valid, otherwise null. */
export function normalizeHexColor(value: string | null | undefined): string | null {
  if (!value) return null;
  const trimmed = value.trim();
  return HEX_COLOR_RE.test(trimmed) ? trimmed.toLowerCase() : null;
}

/** Deterministic fallback color derived from the source ID (FNV-1a 32-bit). */
export function fallbackSourceColor(sourceId: string): string {
  let hash = 0x811c9dc5;
  for (let i = 0; i < sourceId.length; i += 1) {
    hash ^= sourceId.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193);
  }
  const index = (hash >>> 0) % SOURCE_COLOR_PALETTE.length;
  return SOURCE_COLOR_PALETTE[index].hex;
}

export interface SourceColorEntry {
  id: string;
  color?: string | null;
  kind?: string | null;
  repository?: string | null;
  remote?: string | null;
}

/** Build an indexed lookup map from the current source list. */
export function buildSourcesById<T extends SourceColorEntry>(sources?: readonly T[]): Map<string, T> {
  return new Map((sources ?? []).map((source) => [source.id, source]));
}

/**
 * Resolve a source's displayed color from `sourcesById`, falling back deterministically
 * to a palette color derived from `sourceId` when no explicit hex color is set.
 */
export function resolveSourceColor(
  sourceId: string,
  sourcesById?: ReadonlyMap<string, { color?: string | null }> | Record<string, { color?: string | null }>
): string {
  const entry = !sourcesById
    ? undefined
    : sourcesById instanceof Map
      ? sourcesById.get(sourceId)
      : (sourcesById as Record<string, { color?: string | null }>)[sourceId];
  return normalizeHexColor(entry?.color) ?? fallbackSourceColor(sourceId);
}

/** Pick the first palette color not currently used by existing sources (including fallbacks). */
export function pickUnusedSourceColor(existingSources?: Iterable<{ id?: string; color?: string | null }>): string {
  const used = new Set<string>();
  let count = 0;
  if (existingSources) {
    for (const source of existingSources) {
      count += 1;
      const resolved = normalizeHexColor(source.color) ?? (source.id ? fallbackSourceColor(source.id) : null);
      if (resolved) used.add(resolved);
    }
  }
  const unused = SOURCE_COLOR_PALETTE.find((entry) => !used.has(entry.hex));
  return unused ? unused.hex : SOURCE_COLOR_PALETTE[count % SOURCE_COLOR_PALETTE.length].hex;
}

export function sourceKindIcon(kind?: string | null): IconName {
  if (kind === 'github' || kind === 'gitlab' || kind === 'azure_devops') return kind;
  return 'source';
}

export function sourceKindLabel(kind?: string | null): string {
  if (!kind) return 'Source inconnue';
  return KIND_LABELS[kind] || kind;
}
