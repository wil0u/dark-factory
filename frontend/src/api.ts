import type { FactoryState, RunEvent } from './types/factory';

/** Calls the local Dark Factory API; errors carry the backend's message. */
export async function api<T = unknown>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const response = await fetch('/api/v1' + path, {
    method,
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.error?.message || formatDetail(data.detail) || `HTTP ${response.status}`);
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

/** FastAPI validation errors arrive as a list of {loc, msg}. */
function formatDetail(detail: unknown): string {
  if (!detail) return '';
  if (Array.isArray(detail)) {
    return detail
      .map((item) => `${(item.loc || []).filter((part: unknown) => part !== 'body').join('.')} : ${item.msg}`)
      .join(' · ');
  }
  return typeof detail === 'string' ? detail : JSON.stringify(detail);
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
  await api<FactoryState>('/state');
}

export function safeUrl(url?: string | null): string | undefined {
  if (!url) return undefined;
  try {
    const parsed = new URL(url);
    return ['https:', 'http:'].includes(parsed.protocol) ? parsed.href : undefined;
  } catch {
    return undefined;
  }
}

/** A server-sent event: global feed entries, run and plan activity included (those carry run_id or plan_id). */
export type FeedEvent = RunEvent & { id: number; run_id?: string; plan_id?: string; issue_id?: string };
