import type { ToolCallContent, ToolCallLocation, ToolKind } from '@agentclientprotocol/sdk';
import type { ActivityEntry, AgentPlanStep, DiffFile, Run, RunEvent } from '../types/factory';

export const statusLabel: Record<string, string> = {
  detected: 'À examiner',
  queued: 'En file',
  running: 'En cours',
  retrying: 'Nouvelle tentative',
  awaiting_review: 'À revoir',
  reviewed: 'Validé localement',
  ignored: 'Ignoré',
  interrupted: 'Interrompu',
  failed: 'Échec',
  stale: 'À réaccepter',
  completed: 'Terminé',
  // Plans.
  generating: 'En préparation',
  draft: 'Brouillon',
  validated: 'Validé',
  obsolete: 'Obsolète',
};

export const ACTIVE_STATUSES = ['queued', 'running', 'retrying'];
export const TO_EXAMINE_STATUSES = ['detected', 'stale'];

export function getStatusBadgeStyle(status: string): {
  bgClass: string;
  fgClass: string;
  dotClass?: string;
  pulse: boolean;
} {
  switch (status) {
    case 'running':
    case 'queued':
    case 'retrying':
    case 'generating':
      return { bgClass: 'bg-status-info-bg', fgClass: 'text-status-info-fg', dotClass: 'bg-status-info-fg', pulse: true };
    case 'awaiting_review':
    case 'draft':
      return { bgClass: 'bg-status-attention-bg', fgClass: 'text-status-attention-fg', pulse: false };
    case 'reviewed':
    case 'completed':
    case 'validated':
      return { bgClass: 'bg-status-success-bg', fgClass: 'text-status-success-fg', pulse: false };
    case 'failed':
    case 'interrupted':
      return { bgClass: 'bg-status-error-bg', fgClass: 'text-status-error-fg', pulse: false };
    case 'stale':
    case 'obsolete':
      return { bgClass: 'bg-status-reaccept-bg', fgClass: 'text-status-reaccept-fg', pulse: false };
    default:
      return { bgClass: 'bg-status-neutral-bg', fgClass: 'text-status-neutral-fg', pulse: false };
  }
}

export function formatDuration(totalSeconds: number): string {
  const seconds = Math.max(0, Math.floor(totalSeconds));
  const mins = Math.floor(seconds / 60);
  return `${String(mins).padStart(2, '0')}m ${String(seconds % 60).padStart(2, '0')}s`;
}

/** Seconds a run has been working: until it finished, or until `now` while it runs. */
export function runDurationSec(run: Pick<Run, 'started_at' | 'finished_at'> | null | undefined, now = Date.now()) {
  if (!run?.started_at) return 0;
  const end = run.finished_at ? Date.parse(run.finished_at) : now;
  return (end - Date.parse(run.started_at)) / 1000;
}

export function formatTime(at: string): string {
  const date = new Date(at);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleTimeString('fr-FR');
}

export function modeLabel(mode?: string | null): string {
  return mode === 'podman' ? 'Podman' : mode === 'demo' ? 'Démonstration' : 'Local';
}

const eventLabel: Record<string, [string, ActivityEntry['tone']]> = {
  auto_approved: ['Démarrage automatique', 'info'],
  auto_approve_failed: ['Démarrage automatique bloqué', 'error'],
  auto_launch_tags_removed: ['Tags déclencheurs retirés', 'success'],
  auto_launch_tag_cleanup_failed: ['Retrait des tags impossible, nouvelle tentative prévue', 'error'],
  worktree_refreshed: ['Diff et exports du worktree actualisés', 'info'],
  preparing_workspace: ['Préparation de l’espace de travail', 'default'],
  session_started: ['Agent démarré', 'default'],
  turn_completed: ['Tour de l’agent terminé', 'default'],
  permission_allowed: ['Permission accordée', 'info'],
  validation_completed: ['Validation exécutée', 'default'],
  after_run: ['Hook after_run exécuté', 'default'],
  hook_failed: ['Échec d’un hook', 'error'],
  artifact_error: ['Export des changements impossible', 'error'],
  run_finished: ['Exécution terminée', 'success'],
  // Plan generation.
  generation_started: ['Génération du plan lancée', 'default'],
  generation_finished: ['Plan rédigé', 'success'],
  plan_submitted: ['Plan reçu, en attente de validation', 'info'],
  permission_refused: ['Action refusée : la session est en lecture seule', 'info'],
  write_refused: ['Écriture refusée : la session est en lecture seule', 'info'],
  plan_mode: ['Agent passé en mode plan', 'default'],
  plan_mode_unavailable: ['Mode plan indisponible pour cet agent', 'default'],
  model_selected: ['Modèle sélectionné', 'default'],
  cleanup_failed: ['Nettoyage de l’espace de travail impossible', 'error'],
};

const toolKindLabel: Partial<Record<ToolKind, string>> = {
  read: 'Lecture',
  edit: 'Modification',
  delete: 'Suppression',
  move: 'Déplacement',
  search: 'Recherche',
  execute: 'Commande',
  fetch: 'Téléchargement',
};

function lineCount(text?: string | null) {
  return text ? text.split('\n').length : 0;
}

/** The files an agent action touched, with the size of its edits: "a.py (+3 −1), b.py". */
export function toolDetail(locations?: ToolCallLocation[] | null, content?: ToolCallContent[] | null): string | undefined {
  const files = new Map<string, string>();
  for (const item of content ?? []) {
    if (item.type !== 'diff') continue;
    const added = lineCount(item.newText);
    const removed = lineCount(item.oldText);
    files.set(item.path, `${item.path} (+${added} −${removed})`);
  }
  for (const location of locations ?? []) {
    if (!files.has(location.path)) files.set(location.path, location.line ? `${location.path}:${location.line}` : location.path);
  }
  const values = [...files.values()];
  if (!values.length) return undefined;
  return values.length > 4 ? `${values.slice(0, 4).join(', ')} et ${values.length - 4} autre(s)` : values.join(', ');
}

interface ToolState {
  title?: string;
  kind?: ToolKind | null;
}

/** Turns raw run events into readable log lines; streamed text and empty progress are left out. */
export function activityEntries(events: RunEvent[] = []): ActivityEntry[] {
  const tools: Record<string, ToolState> = {};
  const submittedPlans = new Set<string>();
  const entries: ActivityEntry[] = [];
  for (const event of events) {
    let [text, tone]: [string | null, ActivityEntry['tone']] = eventLabel[event.event] || [event.event, 'default'];
    let detail: string | undefined;
    if (event.event === 'plan_submitted' && typeof event.tool_call_id === 'string') {
      submittedPlans.add(event.tool_call_id);
    } else if (event.event === 'agent_update') {
      const data = event.data;
      text = null;
      tone = 'default';
      if (data?.sessionUpdate === 'tool_call') {
        tools[data.toolCallId] = { title: data.title, kind: data.kind };
        const label = data.kind ? toolKindLabel[data.kind] : undefined;
        text = data.title || label || 'Action de l’agent';
        if (label && data.title && !data.title.startsWith(label)) text = `${label} · ${data.title}`;
        tone = 'info';
        detail = toolDetail(data.locations, data.content);
      } else if (data?.sessionUpdate === 'tool_call_update') {
        // The adapter marks ExitPlanMode as failed when we retain the draft in read-only mode.
        if (data.status === 'failed' && submittedPlans.has(data.toolCallId)) continue;
        const tool = (tools[data.toolCallId] ??= {});
        if (data.title) tool.title = data.title;
        if (data.kind) tool.kind = data.kind;
        const name = tool.title || 'Action';
        detail = toolDetail(data.locations, data.content);
        if (data.status === 'completed') [text, tone] = [`✓ ${name}`, 'success'];
        else if (data.status === 'failed') [text, tone] = [`✕ ${name}`, 'error'];
        else text = data.title || null;
      } else if (data?.sessionUpdate === 'plan') {
        const done = data.entries.filter((entry) => entry.status === 'completed').length;
        text = `Plan de l’agent : ${done}/${data.entries.length} étape(s) terminée(s)`;
      }
    } else if (event.event === 'auto_approved' && typeof event.label === 'string' && event.label) {
      text = `Démarrage automatique (tag « ${event.label} »)`;
    } else if (event.event === 'session_started' && Array.isArray(event.mcp_servers) && event.mcp_servers.length) {
      text = `Agent démarré avec les serveurs MCP : ${event.mcp_servers.join(', ')}`;
    } else if (event.event === 'mcp_servers_skipped') {
      const reasons: Record<string, string> = {
        command_not_found: 'commande introuvable',
        agent_ignores_mcp: 'non transmis par l’agent',
      };
      const servers = (Array.isArray(event.servers) ? event.servers : []) as { name: string; reason: string }[];
      text = `Serveurs MCP non utilisés : ${servers.map((s) => `${s.name} (${reasons[s.reason] || s.reason})`).join(', ')}`;
      tone = 'error';
    } else if (event.event === 'validation_completed' && event.command) {
      const ok = event.exit_code === 0;
      text = `${ok ? '✓' : '✕'} ${([] as string[]).concat(event.command).join(' ')}`;
      tone = ok ? 'success' : 'error';
    } else if (event.event === 'generation_started' && event.revision) {
      text = 'Révision du plan lancée';
    } else if (event.event === 'model_selected' && typeof event.model === 'string') {
      text = `Modèle sélectionné : ${event.model}`;
    } else if (event.event === 'generation_finished' && event.error) {
      text = `Génération interrompue : ${event.error.message}`;
      tone = 'error';
    } else if (event.event === 'run_finished' && event.status && event.status !== 'awaiting_review') {
      text = `Exécution terminée : ${statusLabel[event.status] || event.status}`;
      tone = ['failed', 'interrupted'].includes(event.status) ? 'error' : 'default';
    }
    if (text) entries.push(detail ? { at: event.at, text, tone, detail } : { at: event.at, text, tone });
  }
  return entries;
}

/** The agent's latest plan of work: each ACP `plan` update replaces the whole list. */
export function agentPlan(events: RunEvent[] = []): AgentPlanStep[] {
  for (let index = events.length - 1; index >= 0; index -= 1) {
    const data = events[index].event === 'agent_update' ? events[index].data : undefined;
    if (data?.sessionUpdate === 'plan') return data.entries.map(({ content, status }) => ({ content, status }));
  }
  return [];
}

/** Splits a `git diff` / `git format-patch` text into files with their lines. */
export function parseUnifiedDiff(text: string): DiffFile[] {
  const files: DiffFile[] = [];
  let current: DiffFile | null = null;
  let inHunk = false;
  for (const line of text.split('\n')) {
    if (line.startsWith('diff --git ')) {
      const match = / b\/(.+)$/.exec(line);
      current = { path: match ? match[1] : line.slice(11), additions: 0, deletions: 0, lines: [] };
      files.push(current);
      inHunk = false;
    } else if (!current) {
      continue; // format-patch mail headers before the first file
    } else if (line.startsWith('+++ ') && !inHunk) {
      const path = line.slice(4).replace(/^b\//, '');
      if (path !== '/dev/null') current.path = path;
    } else if (line.startsWith('@@')) {
      inHunk = true;
      current.lines.push({ type: 'hunk', content: line });
    } else if (!inHunk) {
      continue; // index, mode and --- headers
    } else if (line === '-- ' || line.startsWith('From ')) {
      inHunk = false; // format-patch signature or next commit
    } else if (line.startsWith('+')) {
      current.additions += 1;
      current.lines.push({ type: 'add', content: line });
    } else if (line.startsWith('-')) {
      current.deletions += 1;
      current.lines.push({ type: 'del', content: line });
    } else if (line.startsWith(' ')) {
      current.lines.push({ type: 'context', content: line });
    }
  }
  return files;
}
