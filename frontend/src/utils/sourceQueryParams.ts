/** Read selected source IDs from a URL query string (?sources=a,b or ?source=a&source=b). */
export function readSourcesFromSearch(search: string): string[] {
  const params = new URLSearchParams(search);
  const raw = [...params.getAll('sources'), ...params.getAll('source'), ...params.getAll('source_id')];
  const seen = new Set<string>();
  const result: string[] = [];
  for (const entry of raw) {
    for (const part of entry.split(',')) {
      const id = part.trim();
      if (id && !seen.has(id)) {
        seen.add(id);
        result.push(id);
      }
    }
  }
  return result;
}

/** Build the next relative URL with the `sources` query parameter synchronized, preserving hash and other params. */
export function buildUrlWithSources(
  pathname: string,
  search: string,
  hash: string,
  selectedSources: string[]
): string {
  const params = new URLSearchParams(search);
  params.delete('source');
  params.delete('source_id');
  const unique = Array.from(new Set(selectedSources.map((s) => s.trim()).filter(Boolean)));
  if (unique.length > 0) {
    params.set('sources', unique.join(','));
  } else {
    params.delete('sources');
  }
  const query = params.toString();
  return `${pathname}${query ? `?${query}` : ''}${hash}`;
}

/** Synchronize selected source IDs into the browser URL without adding history entries. */
export function syncSourcesToUrl(selectedSources: string[]): void {
  if (typeof window === 'undefined') return;
  const current = `${window.location.pathname}${window.location.search}${window.location.hash}`;
  const next = buildUrlWithSources(
    window.location.pathname,
    window.location.search,
    window.location.hash,
    selectedSources
  );
  if (next !== current) {
    window.history.replaceState(null, '', next);
  }
}
