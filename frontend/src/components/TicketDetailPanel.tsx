import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, safeUrl } from '../api';
import type { DetailTab, PullRequest, Run, Ticket } from '../types/factory';
import {
  ACTIVE_STATUSES,
  activityEntries,
  formatDuration,
  formatTime,
  modeLabel,
  parseUnifiedDiff,
  runDurationSec,
} from '../utils/formatters';
import { Icon } from './Icon';
import { ModelPicker } from './ModelPicker';
import { StatusBadge } from './StatusBadge';

export type Decision = 'approve' | 'resume' | 'correct' | 'ignore' | 'review' | 'cancel';

interface TicketDetailPanelProps {
  ticket: Ticket | null;
  /** The ticket's run as listed by /runs; the panel loads its details and events itself. */
  runSummary?: Run;
  /** Bumped when the backend reports activity for this run. */
  runTick?: number;
  activeTab: DetailTab;
  onTabChange: (tab: DetailTab) => void;
  globalExecutionMode: string;
  variant: 'tickets' | 'executions';
  busy: boolean;
  /** `model` is omitted to let the backend pick the default. */
  onDecision: (ticket: Ticket, action: Decision, message?: string, model?: string) => Promise<boolean>;
}

const TABS: { id: DetailTab; label: string }[] = [
  { id: 'ticket', label: 'Ticket' },
  { id: 'resultat', label: 'Résultat' },
  { id: 'diff', label: 'Diff' },
  { id: 'activite', label: 'Activité' },
];

const secondaryButton =
  'inline-flex items-center justify-center gap-gutter-xs px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-lg whitespace-nowrap hover:bg-light-surface-container transition-colors duration-100 disabled:opacity-45 disabled:cursor-not-allowed';
const primaryButton =
  'inline-flex items-center justify-center px-gutter-lg py-gutter-sm rounded bg-light-primary text-light-on-primary font-label text-label-lg whitespace-nowrap hover:bg-light-primary-container transition-colors duration-100 disabled:opacity-45 disabled:cursor-not-allowed';

/** Run details (events included) and its diff, reloaded when the run changes. */
function useRunDetail(runId: string | null | undefined, tick: number, version: string) {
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
  }, [runId, tick]);

  // The patch only changes when the run changes state, not on each streamed event.
  useEffect(() => {
    if (!runId) return;
    let alive = true;
    api<{ text: string; truncated: boolean }>(`/runs/${runId}/diff`)
      .then((value) => alive && setDiff(value))
      .catch((e) => alive && setError(String(e.message || e)));
    return () => {
      alive = false;
    };
  }, [runId, version]);

  return { run, diff, error };
}

function useNow(enabled: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!enabled) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [enabled]);
  return now;
}

function ExternalLink({ url, children }: { url?: string | null; children: ReactNode }) {
  const href = safeUrl(url);
  if (!href) return null;
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer noopener"
      className="inline-flex items-center justify-center gap-gutter-xs px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-light-primary"
    >
      <span>{children}</span>
      <Icon name="open_in_new" size={14} />
    </a>
  );
}

function ExportLinks({ run, compact = false }: { run: Run; compact?: boolean }) {
  const size = compact ? 'py-gutter-xs text-label-md' : 'py-gutter-sm text-label-md';
  const className = `inline-flex items-center justify-center px-gutter-md ${size} rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100`;
  return (
    <div className="flex items-center gap-gutter-sm">
      <a
        className={className}
        href={`/api/v1/runs/${run.id}/artifacts/changes.patch`}
        download
        title="Toutes les modifications de la tâche, commitées ou non, à appliquer avec git apply"
      >
        Exporter le patch
      </a>
      <a
        className={className}
        href={`/api/v1/runs/${run.id}/artifacts/changes.bundle`}
        download
        title="Les commits de la branche de tâche, à récupérer avec git fetch"
      >
        Exporter les commits
      </a>
    </div>
  );
}

/** Publishing is the operator's act: two clicks, and only for a GitHub ticket's local worktree. */
function PullRequestAction({ run, onPublished }: { run: Run; onPublished?: () => void }) {
  const [published, setPublished] = useState<PullRequest | null>(run.pull_request ?? null);
  const [confirming, setConfirming] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    setPublished(run.pull_request ?? null);
    setConfirming(false);
    setError('');
  }, [run.id, run.pull_request?.head_sha]);

  const publish = async () => {
    setPublishing(true);
    setError('');
    try {
      const result = await api<Run>(`/runs/${run.id}/pull-request`, 'POST');
      setPublished(result.pull_request ?? null);
      setConfirming(false);
      onPublished?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setPublishing(false);
    }
  };

  const link = published ? safeUrl(published.url) : undefined;
  const branch = run.workspace?.branch;
  return (
    <div className="flex flex-col gap-gutter-sm p-gutter-md rounded border border-light-outline-variant bg-light-surface-container-low">
      <div className="flex flex-wrap items-center justify-between gap-gutter-md">
        <div className="flex flex-col gap-gutter-xs min-w-0">
          <span className="font-title text-title-sm text-light-on-surface">Pull request GitHub</span>
          {published ? (
            <span className="font-body text-body-sm text-light-on-surface-variant">
              {link ? (
                <a href={link} target="_blank" rel="noreferrer" className="text-light-primary underline inline-flex items-center gap-gutter-xs">
                  PR #{published.number} <Icon name="open_in_new" size={14} />
                </a>
              ) : (
                <>PR #{published.number}</>
              )}{' '}
              vers <span className="font-mono text-mono-xs">{published.base}</span>. Après une correction, mettez-la à jour.
            </span>
          ) : (
            <span className="font-body text-body-sm text-light-on-surface-variant">
              Publie la branche <span className="font-mono text-mono-xs break-all">{branch}</span> sur GitHub et ouvre une PR
              liée au ticket. Relisez le diff avant.
            </span>
          )}
        </div>
        {confirming ? (
          <div className="flex items-center gap-gutter-sm shrink-0">
            <button type="button" disabled={publishing} onClick={publish} className={primaryButton}>
              {publishing ? 'Publication...' : published ? 'Confirmer la mise à jour' : 'Confirmer la publication'}
            </button>
            <button
              type="button"
              disabled={publishing}
              onClick={() => setConfirming(false)}
              className="font-label text-label-md text-light-on-surface-variant hover:text-light-on-surface"
            >
              Annuler
            </button>
          </div>
        ) : (
          <button type="button" onClick={() => setConfirming(true)} className={secondaryButton}>
            {published ? 'Mettre à jour la PR' : 'Créer la PR'}
          </button>
        )}
      </div>
      {error && (
        <div role="alert" className="px-gutter-md py-gutter-sm rounded flex items-center gap-gutter-sm bg-status-error-bg text-status-error-fg font-body text-body-sm break-words">
          <Icon name="error" size={16} />
          <span className="min-w-0">{error}</span>
        </div>
      )}
    </div>
  );
}

export function TicketDetailPanel({
  ticket,
  runSummary,
  runTick = 0,
  activeTab,
  onTabChange,
  globalExecutionMode,
  variant,
  busy,
  onDecision,
}: TicketDetailPanelProps) {
  const [selectedFileIndex, setSelectedFileIndex] = useState(0);
  const [correctionText, setCorrectionText] = useState('');
  const [model, setModel] = useState('');
  const runId = ticket?.run_id;
  const { run: detail, diff, error: loadError } = useRunDetail(
    runId,
    runTick,
    `${runSummary?.status}|${runSummary?.finished_at}`
  );
  const run = detail ?? runSummary ?? null;
  const active = Boolean(ticket && ACTIVE_STATUSES.includes(ticket.status));
  const now = useNow(active);
  const diffFiles = useMemo(() => parseUnifiedDiff(diff.text), [diff.text]);
  const activity = useMemo(() => activityEntries(detail?.events), [detail?.events]);

  useEffect(() => {
    setSelectedFileIndex(0);
    setCorrectionText('');
    setModel('');
  }, [ticket?.id]);

  if (!ticket) {
    return (
      <div className="col-span-12 lg:col-span-7 rounded-md bg-light-surface-container-lowest border border-light-outline-variant p-gutter-xl flex flex-col items-center justify-center min-h-[420px] text-center gap-gutter-sm">
        <Icon name="inbox" size={28} className="text-light-on-surface-variant" />
        <p className="font-headline text-headline-sm text-light-on-surface">Aucun élément sélectionné</p>
        <p className="font-body text-body-sm text-light-on-surface-variant max-w-sm">
          Sélectionnez un ticket dans la liste de gauche ou modifiez votre filtre pour afficher les détails.
        </p>
      </div>
    );
  }

  const effectiveMode = run?.execution_mode || globalExecutionMode;
  // A run made in another mode, or whose worktree was cleaned, cannot be resumed: start afresh.
  const freshRun = Boolean(run && ((run.execution_mode || 'podman') !== globalExecutionMode || run.workspace_removed));
  const duration = formatDuration(runDurationSec(run, now));
  const branch = run?.workspace?.branch || run?.artifacts?.branch;
  const activeDiffFile = diffFiles[selectedFileIndex] ?? diffFiles[0] ?? null;
  const priority = ticket.issue.priority ? ` · Priorité ${ticket.issue.priority}` : '';
  const metaLine =
    variant === 'executions' && run
      ? `${ticket.source_id} · ${ticket.issue.state}${priority} · Mode ${modeLabel(effectiveMode)}${run.model ? ` · Modèle ${run.model}` : ''} · ${duration}`
      : `${ticket.source_id} · ${ticket.issue.state}${priority}`;
  const modeBannerText =
    effectiveMode === 'podman'
      ? "Mode Podman : l'agent s'exécute dans un conteneur isolé sur le worktree dédié."
      : effectiveMode === 'demo'
        ? 'Démonstration : agent déterministe, aucun modèle ni board distant.'
        : "Mode local : l'agent agit sur votre machine. Accepter la tâche autorise ses demandes ponctuelles de permission.";
  const ineligibleText = ticket.routing_conflict
    ? 'Ce ticket est associé à plusieurs dépôts ou workflows incompatibles.'
    : 'Ce ticket ne remplit pas les conditions de lancement du workflow.';

  const decide = (action: Decision, message?: string) =>
    ['approve', 'resume', 'correct'].includes(action) && model
      ? onDecision(ticket, action, message, model)
      : onDecision(ticket, action, message);
  // A resume or a correction keeps the previous run's model unless another one is chosen.
  const picker = (id: string, continues: boolean) => (
    <ModelPicker
      id={id}
      sourceId={ticket.source_id}
      value={model}
      onChange={setModel}
      inherited={continues ? run?.model : null}
      disabled={busy}
    />
  );
  const submitCorrection = async () => {
    const trimmed = correctionText.trim();
    if (trimmed && (await decide(freshRun ? 'approve' : 'correct', trimmed))) setCorrectionText('');
  };

  return (
    <div className="col-span-12 lg:col-span-7 rounded-md bg-light-surface-container-lowest border border-light-outline-variant flex flex-col overflow-hidden">
      {/* En-tête du ticket */}
      <div className="p-gutter-xl border-b border-light-outline-variant flex flex-col gap-gutter-md">
        <div className="flex flex-wrap items-start justify-between gap-gutter-md">
          <div className="flex flex-col gap-gutter-xs min-w-0 flex-1">
            <div className="flex items-center gap-gutter-sm">
              <span className="font-mono text-mono-md text-light-on-surface font-medium">{ticket.issue.identifier}</span>
              <StatusBadge status={ticket.status} />
            </div>
            <h2 className="font-headline text-headline-md text-light-on-surface break-words">{ticket.issue.title}</h2>
            <p className="font-body text-body-sm text-light-on-surface-variant tabular-nums">{metaLine}</p>
          </div>
          <div className="flex items-center gap-gutter-sm shrink-0">
            <ExternalLink url={ticket.issue.url}>Ouvrir le ticket</ExternalLink>
            <ExternalLink url={ticket.issue.board_url}>Ouvrir le board</ExternalLink>
          </div>
        </div>

        <div
          role="note"
          className="flex items-start gap-gutter-md px-gutter-md py-gutter-sm rounded border border-light-outline-variant bg-light-surface-container-low text-light-on-surface"
        >
          <Icon name="info" className="text-light-primary mt-0.5" />
          <p className="font-body text-body-sm text-light-on-surface-variant">{modeBannerText}</p>
        </div>
      </div>

      {/* Onglets */}
      <div className="px-gutter-xl pt-gutter-md flex-1 flex flex-col">
        <div className="w-full flex-1 flex flex-col">
          <div
            role="tablist"
            aria-label="Sections du ticket"
            className="flex items-center gap-gutter-xl border-b border-light-outline-variant overflow-x-auto"
          >
            {TABS.map((tab) => {
              const isSelected = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  id={`tab-${tab.id}`}
                  aria-selected={isSelected}
                  aria-controls={`panel-${tab.id}`}
                  tabIndex={isSelected ? 0 : -1}
                  onClick={() => onTabChange(tab.id)}
                  className={`pb-gutter-sm border-b-2 font-label text-label-lg whitespace-nowrap shrink-0 transition-colors duration-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-light-primary ${
                    isSelected
                      ? 'border-light-primary text-light-primary'
                      : 'border-transparent text-light-on-surface-variant hover:text-light-on-surface'
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          {loadError && (
            <p role="alert" className="mt-gutter-md px-gutter-md py-gutter-sm rounded bg-status-error-bg text-status-error-fg font-body text-body-sm">
              {loadError}
            </p>
          )}

          {activeTab === 'ticket' && (
            <div role="tabpanel" id="panel-ticket" aria-labelledby="tab-ticket" tabIndex={0} className="py-gutter-lg flex flex-col gap-gutter-lg">
              <div className="flex flex-col gap-gutter-sm">
                <h3 className="font-title text-title-sm text-light-on-surface">Description</h3>
                <p className="font-body text-body-md text-light-on-surface-variant max-w-prose whitespace-pre-line text-pretty break-words">
                  {ticket.issue.description || 'Aucune description.'}
                </p>
              </div>
              {ticket.issue.labels.length > 0 && (
                <div className="flex flex-col gap-gutter-sm">
                  <h3 className="font-title text-title-sm text-light-on-surface">Labels</h3>
                  <div className="flex flex-wrap items-center gap-gutter-xs">
                    {ticket.issue.labels.map((label) => (
                      <span key={label} className="px-gutter-sm py-0.5 rounded-full bg-light-surface-container text-light-on-surface-variant font-label text-label-sm">
                        {label}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {activeTab === 'resultat' && (
            <div role="tabpanel" id="panel-resultat" aria-labelledby="tab-resultat" tabIndex={0} className="py-gutter-lg flex flex-col gap-gutter-lg">
              <div className="flex flex-col gap-gutter-md">
                <h3 className="font-headline text-headline-sm text-light-on-surface">Compte rendu de l&apos;agent</h3>
                <p className="font-body text-body-md text-light-on-surface max-w-prose whitespace-pre-wrap break-words text-pretty">
                  {run?.final_message || (run ? 'Le compte rendu apparaîtra après l’exécution.' : 'Aucune exécution pour ce ticket.')}
                </p>
              </div>

              {run && (
                <div className="p-gutter-md rounded bg-light-surface-container-low border border-light-outline-variant grid grid-cols-1 gap-gutter-xs">
                  <div className="flex items-center gap-gutter-sm font-body text-body-sm text-light-on-surface-variant">
                    <span>Mode d&apos;exécution :</span>
                    <span className="font-mono text-mono-xs text-light-on-surface">{modeLabel(effectiveMode)}</span>
                  </div>
                  {branch && (
                    <div className="flex items-center gap-gutter-sm font-body text-body-sm text-light-on-surface-variant">
                      <span>Branche :</span>
                      <span className="font-mono text-mono-xs text-light-on-surface break-all">{branch}</span>
                    </div>
                  )}
                  {run.workspace?.path && (
                    <div className="flex items-center gap-gutter-sm font-body text-body-sm text-light-on-surface-variant">
                      <span>Worktree :</span>
                      <span className="font-mono text-mono-xs text-light-on-surface break-all">{run.workspace.path}</span>
                    </div>
                  )}
                  {run.workspace_removed && (
                    <p className="font-body text-body-sm text-light-on-surface-variant">Worktree nettoyé ; branche et exports conservés.</p>
                  )}
                </div>
              )}

              {run && run.validations.length > 0 && (
                <div className="flex flex-col gap-gutter-sm">
                  <h4 className="font-title text-title-sm text-light-on-surface">Validations automatiques</h4>
                  <div className="flex flex-col gap-gutter-sm">
                    {run.validations.map((check, index) => {
                      const passed = check.exit_code === 0;
                      return (
                        <details key={index} className="rounded border border-light-outline-variant bg-light-surface-container-lowest">
                          <summary
                            className={`px-gutter-md py-gutter-sm cursor-pointer flex items-center justify-between gap-gutter-md font-mono text-mono-sm ${
                              passed ? 'text-status-success-fg' : 'text-status-error-fg'
                            }`}
                          >
                            <span className="break-all">
                              {passed ? '✓' : '✕'} {check.command.join(' ')}
                            </span>
                            <span className="font-body text-body-sm text-light-on-surface-variant shrink-0">
                              {passed ? 'Réussi' : `Code ${check.exit_code ?? '?'}`}
                            </span>
                          </summary>
                          <pre className="px-gutter-md py-gutter-sm border-t border-light-outline-variant bg-light-surface-container-low font-mono text-mono-xs text-light-on-surface overflow-x-auto whitespace-pre-wrap">
                            {check.output}
                            {check.truncated ? '\n… (sortie tronquée)' : ''}
                          </pre>
                        </details>
                      );
                    })}
                  </div>
                </div>
              )}

              {run?.artifacts && (
                <p className="font-body text-body-sm text-light-on-surface-variant">Un résultat disponible reste à vérifier par un humain.</p>
              )}
            </div>
          )}

          {activeTab === 'diff' && (
            <div role="tabpanel" id="panel-diff" aria-labelledby="tab-diff" tabIndex={0} className="py-gutter-lg flex flex-col gap-gutter-md">
              <div className="flex flex-wrap items-center justify-between gap-gutter-md">
                <h3 className="font-headline text-headline-sm text-light-on-surface">Changements proposés</h3>
                {run?.artifacts && <ExportLinks run={run} compact />}
              </div>

              {diff.truncated && (
                <p className="px-gutter-md py-gutter-sm rounded bg-status-attention-bg text-status-attention-fg font-body text-body-sm">
                  Diff tronqué à 1 Mio : exportez le patch pour le voir en entier.
                </p>
              )}

              {diffFiles.length === 0 ? (
                <div className="p-gutter-lg rounded border border-light-outline-variant bg-light-surface-container-low text-center">
                  <p className="font-body text-body-sm text-light-on-surface-variant">Aucun changement généré pour ce ticket pour le moment.</p>
                </div>
              ) : (
                <>
                  <div className="p-gutter-sm rounded border border-light-outline-variant bg-light-surface-container-low flex flex-col gap-gutter-xs">
                    {diffFiles.map((file, index) => (
                      <button
                        key={`${index}-${file.path}`}
                        type="button"
                        onClick={() => setSelectedFileIndex(index)}
                        className={`w-full flex items-center justify-between px-gutter-sm py-gutter-xs rounded-sm font-mono text-mono-xs text-left transition-colors duration-100 ${
                          index === selectedFileIndex
                            ? 'bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface'
                            : 'hover:bg-light-surface-container text-light-on-surface'
                        }`}
                      >
                        <span className="truncate">{file.path}</span>
                        <span className="text-light-on-surface-variant tabular-nums shrink-0 ml-2">
                          +{file.additions} -{file.deletions}
                        </span>
                      </button>
                    ))}
                  </div>

                  {activeDiffFile && (
                    <div className="rounded border border-light-outline-variant overflow-hidden">
                      <div className="px-gutter-md py-gutter-sm bg-light-surface-container-low border-b border-light-outline-variant">
                        <span className="font-mono text-mono-xs text-light-on-surface break-all">{activeDiffFile.path}</span>
                      </div>
                      <div className="bg-light-surface-container-lowest font-mono text-mono-xs overflow-x-auto max-h-[480px] overflow-y-auto divide-y divide-light-surface-container">
                        {activeDiffFile.lines.map((line, index) => {
                          const rowClass =
                            line.type === 'del'
                              ? 'bg-status-error-bg text-status-error-fg'
                              : line.type === 'add'
                                ? 'bg-status-success-bg text-status-success-fg'
                                : line.type === 'hunk'
                                  ? 'bg-light-surface-container-low text-light-on-surface-variant'
                                  : 'text-light-on-surface-variant';
                          return (
                            <div key={index} className={`px-gutter-md py-0.5 whitespace-pre ${rowClass}`}>
                              {line.content}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          )}

          {activeTab === 'activite' && (
            <div role="tabpanel" id="panel-activite" aria-labelledby="tab-activite" tabIndex={0} className="py-gutter-lg flex flex-col gap-gutter-md">
              <div className="flex items-center justify-between gap-gutter-md">
                <h3 className="font-headline text-headline-sm text-light-on-surface">Journal de l&apos;exécution</h3>
                {run?.started_at && (
                  <span className="font-mono text-mono-xs text-light-on-surface-variant tabular-nums">Durée : {duration}</span>
                )}
              </div>
              {!run ? (
                <p className="font-body text-body-sm text-light-on-surface-variant">Aucune exécution.</p>
              ) : activity.length === 0 ? (
                <p className="font-body text-body-sm text-light-on-surface-variant">
                  {detail ? 'Aucune activité pour le moment.' : 'Chargement du journal…'}
                </p>
              ) : (
                <ol className="flex flex-col gap-gutter-sm border-l border-light-outline-variant pl-gutter-md">
                  {activity.map((entry, index) => {
                    const toneClass =
                      entry.tone === 'success'
                        ? 'font-mono text-mono-xs text-status-success-fg'
                        : entry.tone === 'error'
                          ? 'font-mono text-mono-xs text-status-error-fg'
                          : entry.tone === 'info'
                            ? 'font-body text-body-sm text-status-info-fg'
                            : 'font-body text-body-sm text-light-on-surface';
                    return (
                      <li key={index} className="flex items-baseline gap-gutter-md">
                        <time className="font-mono text-mono-xs text-light-on-surface-variant tabular-nums shrink-0">{formatTime(entry.at)}</time>
                        <span className={`${toneClass} break-words min-w-0`}>{entry.text}</span>
                      </li>
                    );
                  })}
                </ol>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Actions : chaque bouton correspond à une décision de l'API */}
      <div
        id="detail-actions"
        className="px-gutter-xl py-gutter-md border-t border-light-outline-variant bg-light-surface-container-low flex flex-col gap-gutter-md"
      >
        {run?.error && !active && (
          <div role="alert" className="p-gutter-md rounded bg-light-error-container text-light-on-error-container font-body text-body-sm break-words">
            {run.error.message}
          </div>
        )}

        {['detected', 'stale', 'ignored'].includes(ticket.status) && (
          <div className="flex flex-wrap items-center justify-between gap-gutter-md">
            <span className="font-body text-body-sm text-light-on-surface-variant">
              {!ticket.eligible
                ? ineligibleText
                : ticket.status === 'ignored'
                  ? 'Ce ticket a été ignoré localement. Vous pouvez encore le lancer.'
                  : ticket.status === 'stale'
                    ? 'Le ticket a changé depuis votre décision : relisez-le avant de le relancer.'
                    : "L'agent créera la branche dédiée et attendra votre relecture."}
            </span>
            <div className="flex items-center gap-gutter-sm shrink-0">
              {ticket.status !== 'ignored' && (
                <button type="button" disabled={busy} onClick={() => decide('ignore')} className={secondaryButton}>
                  Ignorer
                </button>
              )}
              {ticket.eligible && picker('model-launch', false)}
              <button type="button" disabled={busy || !ticket.eligible} onClick={() => decide('approve')} className={primaryButton}>
                Accepter et lancer →
              </button>
            </div>
          </div>
        )}

        {['failed', 'interrupted'].includes(ticket.status) && (
          <div className="flex flex-wrap items-center justify-between gap-gutter-md">
            <span className="font-body text-body-sm text-light-on-surface-variant">
              {!ticket.eligible
                ? ineligibleText
                : freshRun
                  ? 'Cette exécution ne peut pas être reprise : un nouveau lancement repartira de zéro.'
                  : "L'exécution s'est arrêtée avant la fin du workflow."}
            </span>
            <div className="flex items-center gap-gutter-sm shrink-0">
              <button type="button" disabled={busy} onClick={() => decide('ignore')} className={secondaryButton}>
                Ignorer
              </button>
              {ticket.eligible && picker('model-resume', !freshRun)}
              <button
                type="button"
                disabled={busy || !ticket.eligible}
                onClick={() => decide(freshRun ? 'approve' : 'resume')}
                className={primaryButton}
              >
                {freshRun ? 'Nouveau lancement →' : 'Reprendre →'}
              </button>
            </div>
          </div>
        )}

        {active && (
          <div className="flex flex-wrap items-center justify-between gap-gutter-md">
            <span className="font-body text-body-sm text-light-on-surface-variant">
              {branch ? (
                <>
                  Exécution active dans <span className="font-mono text-mono-xs text-light-on-surface">{branch}</span>
                </>
              ) : (
                'Exécution active.'
              )}
            </span>
            <button
              type="button"
              disabled={busy}
              onClick={() => decide('cancel')}
              className={`${secondaryButton} text-light-error`}
            >
              Annuler l&apos;exécution
            </button>
          </div>
        )}

        {ticket.status === 'reviewed' && (
          <div className="flex flex-wrap items-center justify-between gap-gutter-md">
            <div className="flex flex-col gap-gutter-xs">
              <span className="font-label text-label-lg text-status-success-fg">
                {run?.pull_request ? (
                  <>
                    Résultat validé — PR #{run.pull_request.number} ouverte vers{' '}
                    <span className="font-mono text-mono-xs">{run.pull_request.base}</span>
                  </>
                ) : (
                  'Résultat validé — branche locale, pas encore publiée'
                )}
              </span>
              {branch && <span className="font-mono text-mono-xs text-light-on-surface-variant break-all">{branch}</span>}
            </div>
            {run?.artifacts && <ExportLinks run={run} />}
          </div>
        )}

        {run &&
          ticket.id.startsWith('gh:') &&
          ticket.run_id === run.id &&
          run.execution_mode === 'local' &&
          !run.workspace_removed &&
          run.workspace &&
          (ticket.status === 'awaiting_review' || ticket.status === 'reviewed') && <PullRequestAction run={run} />}

        {/* Après validation, on ne relance pas de zéro (#12) : seule une correction repart du travail fait. */}
        {(ticket.status === 'awaiting_review' || (ticket.status === 'reviewed' && !freshRun)) && (
          <div className="flex flex-col sm:flex-row sm:items-end gap-gutter-md">
            <div className="flex-1 flex flex-col gap-gutter-xs">
              <label htmlFor="correction-input" className="font-label text-label-sm text-light-on-surface-variant">
                Correction souhaitée
              </label>
              <textarea
                id="correction-input"
                rows={2}
                maxLength={20000}
                value={correctionText}
                onChange={(e) => setCorrectionText(e.target.value)}
                placeholder="Précisez la correction attendue..."
                className="w-full rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-md py-gutter-xs font-body text-body-sm text-light-on-surface placeholder:text-light-on-surface-variant focus:border-light-primary focus:outline-none"
              />
            </div>
            <div className="flex flex-wrap items-center gap-gutter-sm shrink-0">
              {picker('model-correction', !freshRun)}
              <button
                type="button"
                disabled={busy || correctionText.trim().length === 0}
                onClick={submitCorrection}
                className={secondaryButton}
              >
                {freshRun ? 'Nouveau lancement avec correction' : 'Demander une correction'}
              </button>
              {ticket.status === 'awaiting_review' && (
                <button type="button" disabled={busy} onClick={() => decide('review')} className={primaryButton}>
                  Valider localement ✓
                </button>
              )}
            </div>
          </div>
        )}

        {ticket.status === 'completed' && (
          <span className="font-body text-body-sm text-light-on-surface-variant">
            Ticket clos dans le board (par exemple au merge de sa PR) : plus rien à faire. Il redevient à examiner s’il est rouvert.
          </span>
        )}
      </div>
    </div>
  );
}
