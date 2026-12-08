export async function api<T = any>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const response = await fetch('/api/v1' + path, {
    method, headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.error?.message || JSON.stringify(data.detail || `HTTP ${response.status}`));
  }
  return response.status === 204 ? undefined as T : response.json();
}

export async function authenticate() {
  const params = new URLSearchParams(location.hash.slice(1));
  const token = params.get('token');
  if (token) {
    // Remove the bootstrap credential before rendering links or initiating other requests.
    history.replaceState(null, '', location.pathname);
    const result = await fetch('/api/v1/session', { method: 'POST', headers: { Authorization: `Bearer ${token}` } });
    if (!result.ok) throw new Error('Authentification locale impossible. Rouvrez l’application.');
  }
  await api('/state');
}

export type Ticket = {
  id: string; source_id: string; status: string; run_id: string | null; eligible: boolean;
  routing_conflict?: boolean;
  issue: { identifier: string; title: string; description: string | null; state: string;
    labels: string[]; priority: number | null; url: string | null; board_url: string | null; };
};

export const statusLabel: Record<string, string> = {
  detected: 'À examiner', queued: 'En file', running: 'En cours', retrying: 'Nouvelle tentative',
  awaiting_review: 'À revoir', reviewed: 'Validé localement', ignored: 'Ignoré', interrupted: 'Interrompu',
  failed: 'Échec', stale: 'À réaccepter', completed: 'Terminé',
};

export function safeUrl(url?: string | null): string | undefined {
  if (!url) return undefined;
  try { const parsed = new URL(url); return ['https:', 'http:'].includes(parsed.protocol) ? parsed.href : undefined; }
  catch { return undefined; }
}
