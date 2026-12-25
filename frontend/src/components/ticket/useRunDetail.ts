import { useEffect, useState } from 'react';
import { api } from '../../api';
import type { Run } from '../../types/factory';

/** Run details (events included) and its diff, reloaded when the run changes. */
export function useRunDetail(runId: string | null | undefined, tick: number, version: string) {
  const [refresh, setRefresh] = useState(0);
  const [run, setRun] = useState<Run | null>(null);
  const [diff, setDiff] = useState<{ text: string; truncated: boolean }>({ text: '', truncated: false });
  const [error, setError] = useState('');

  useEffect(() => {
    setRun(null);
    setDiff({ text: '', truncated: false });
    setError('');
  }, [runId]);

  useEffect(() => {
    if (!runId) return;
    let alive = true;
    api<Run>(`/runs/${runId}`)
      .then((value) => alive && (setRun(value), setError('')))
      .catch((e) => alive && setError(String(e.message || e)));
    return () => {
      alive = false;
    };
  }, [runId, tick, refresh]);

  // Reload after an export, without fetching a patch for each streamed agent event.
  useEffect(() => {
    if (!runId) return;
    let alive = true;
    api<{ text: string; truncated: boolean }>(`/runs/${runId}/diff`)
      .then((value) => alive && setDiff(value))
      .catch((e) => alive && setError(String(e.message || e)));
    return () => {
      alive = false;
    };
  }, [runId, version, refresh]);

  return { run, diff, error, reload: () => setRefresh(previous => previous + 1) };
}

export function useNow(enabled: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!enabled) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [enabled]);
  return now;
}
