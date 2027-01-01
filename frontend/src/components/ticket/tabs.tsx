import { lazy, Suspense, useMemo, useState } from 'react';
import type { ActivityEntry, AgentPlanStep, Run, Ticket } from '../../types/factory';
import { activityEntries, agentPlan, formatTime, modeLabel, parseUnifiedDiff } from '../../utils/formatters';
import { Markdown } from '../../utils/markdown';
import { Documents } from './Documents';
import { ExportLinks } from './links';

const AzureDescription = lazy(() => import('./AzureDescription'));

const panelClass = 'py-gutter-lg sm:py-gutter-xl flex flex-col';

export function TicketTab({ ticket, kind }: { ticket: Ticket; kind?: string | null }) {
  const description = ticket.issue.description;
  return (
    <div role="tabpanel" id="panel-ticket" aria-labelledby="tab-ticket" tabIndex={0} className={`${panelClass} gap-gutter-lg`}>
      <div className="flex flex-col gap-gutter-sm">
        <h3 className="font-title text-title-sm text-light-on-surface">Description</h3>
        <div className="font-body text-body-md text-light-on-surface-variant max-w-prose whitespace-pre-line break-words">
          {!description?.trim() ? 'Aucune description.' : kind === 'azure_devops' ? (
            <Suspense fallback="Chargement de la description…">
              <AzureDescription text={description} />
            </Suspense>
          ) : description}
        </div>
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
  );
}

export function ResultTab({ run, mode, branch }: { run: Run | null; mode: string; branch?: string | null }) {
  return (
    <div role="tabpanel" id="panel-resultat" aria-labelledby="tab-resultat" tabIndex={0} className={`${panelClass} gap-gutter-lg`}>
      <div className="flex flex-col gap-gutter-md">
        <h3 className="font-headline text-headline-sm text-light-on-surface">Compte rendu de l&apos;agent</h3>
        {run && <Documents runId={run.id} items={run.steps?.flatMap(step => step.type === 'approval' ? [] : step.artifacts ?? [])} />}
        {run?.final_message ? (
          <Markdown text={run.final_message} />
        ) : (
          <p className="font-body text-body-md text-light-on-surface-variant max-w-prose">
            {run ? 'Le compte rendu apparaîtra après l’exécution.' : 'Aucune exécution pour ce ticket.'}
          </p>
        )}
      </div>

      {run && (
        <div className="p-gutter-md rounded bg-light-surface-container-low border border-light-outline-variant grid grid-cols-1 gap-gutter-xs">
          <div className="flex items-center gap-gutter-sm font-body text-body-sm text-light-on-surface-variant">
            <span>Mode d&apos;exécution :</span>
            <span className="font-mono text-mono-xs text-light-on-surface">{modeLabel(mode)}</span>
          </div>
          {run.trigger === 'auto' && (
            <div className="flex items-center gap-gutter-sm font-body text-body-sm text-light-on-surface-variant">
              <span>Déclenchement :</span>
              <span className="font-mono text-mono-xs text-light-on-surface">
                {run.trigger_label ? `Automatique (tag « ${run.trigger_label} »)` : 'Automatique'}
              </span>
            </div>
          )}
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
  );
}

/** Mounted per ticket (keyed by the parent), so the selected file resets on each ticket. */
export function DiffTab({ run, diff }: { run: Run | null; diff: { text: string; truncated: boolean } }) {
  const [selectedFileIndex, setSelectedFileIndex] = useState(0);
  const diffFiles = useMemo(() => parseUnifiedDiff(diff.text), [diff.text]);
  const activeDiffFile = diffFiles[selectedFileIndex] ?? diffFiles[0] ?? null;

  return (
    <div role="tabpanel" id="panel-diff" aria-labelledby="tab-diff" tabIndex={0} className={`${panelClass} gap-gutter-md`}>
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
  );
}

export function ActivityTab({ run, detail, duration }: { run: Run | null; detail: Run | null; duration: string }) {
  const activity = useMemo(() => activityEntries(detail?.events), [detail?.events]);
  const steps = useMemo(() => agentPlan(detail?.events), [detail?.events]);
  return (
    <div role="tabpanel" id="panel-activite" aria-labelledby="tab-activite" tabIndex={0} className={`${panelClass} gap-gutter-md`}>
      <div className="flex items-center justify-between gap-gutter-md">
        <h3 className="font-headline text-headline-sm text-light-on-surface">Journal de l&apos;exécution</h3>
        {run?.started_at && <span className="font-mono text-mono-xs text-light-on-surface-variant tabular-nums">Durée : {duration}</span>}
      </div>
      {steps.length > 0 && <AgentPlanSteps steps={steps} />}
      {!run ? (
        <p className="font-body text-body-sm text-light-on-surface-variant">Aucune exécution.</p>
      ) : activity.length === 0 ? (
        <p className="font-body text-body-sm text-light-on-surface-variant">
          {detail ? 'Aucune activité pour le moment.' : 'Chargement du journal…'}
        </p>
      ) : (
        <ActivityLog entries={activity} />
      )}
    </div>
  );
}

/** Readable log lines, oldest first. */
export function ActivityLog({ entries }: { entries: ActivityEntry[] }) {
  return (
    <ol className="flex flex-col gap-gutter-sm border-l border-light-outline-variant pl-gutter-md">
      {entries.map((entry, index) => {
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
            <span className="flex flex-col min-w-0">
              <span className={`${toneClass} break-words`}>{entry.text}</span>
              {entry.detail && <span className="font-mono text-mono-xs text-light-on-surface-variant break-all">{entry.detail}</span>}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

const STEP_MARK: Record<AgentPlanStep['status'], string> = { completed: '✓', in_progress: '▸', pending: '○' };
const STEP_LABEL: Record<AgentPlanStep['status'], string> = { completed: 'terminée', in_progress: 'en cours', pending: 'à faire' };

/** The agent's own checklist, as it last announced it. */
export function AgentPlanSteps({ steps }: { steps: AgentPlanStep[] }) {
  const done = steps.filter((step) => step.status === 'completed').length;
  return (
    <section aria-label="Étapes de l’agent" className="flex flex-col gap-gutter-xs p-gutter-md rounded border border-light-outline-variant bg-light-surface-container-low">
      <h4 className="font-label text-label-md text-light-on-surface">
        Étapes de l&apos;agent <span className="text-light-on-surface-variant tabular-nums">· {done}/{steps.length}</span>
      </h4>
      <ul className="flex flex-col gap-0.5">
        {steps.map((step, index) => (
          <li
            key={index}
            aria-label={`${step.content} (${STEP_LABEL[step.status]})`}
            className={`flex items-baseline gap-gutter-sm font-body text-body-sm break-words ${
              step.status === 'completed'
                ? 'text-light-on-surface-variant line-through'
                : step.status === 'in_progress'
                  ? 'text-light-primary font-medium'
                  : 'text-light-on-surface'
            }`}
          >
            <span aria-hidden="true" className="font-mono shrink-0 w-3 no-underline">{STEP_MARK[step.status]}</span>
            <span>{step.content}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
