import { useMemo, useState } from 'react';
import { StatusBadge } from '../components/StatusBadge';
import { TicketDetailPanel } from '../components/TicketDetailPanel';
import { DetailTab, ExecutionMode, TicketItem } from '../types/factory';
import { formatDuration } from '../utils/formatters';

interface ExecutionsViewProps {
  tickets: TicketItem[];
  selectedTicketId: string;
  onSelectTicket: (id: string) => void;
  globalExecutionMode: ExecutionMode;
  onRefresh: () => void;
  isRefreshing: boolean;
  onAcceptAndLaunch: (id: string) => void;
  onIgnore: (id: string) => void;
  onRestore: (id: string) => void;
  onCancelRun: (id: string) => void;
  onResumeRun: (id: string) => void;
  onValidateLocally: (id: string) => void;
  onRequestFix: (id: string, feedback: string) => void;
  onOpenExternalPreview: (kind: 'ticket' | 'board', ticket: TicketItem) => void;
  onNotify: (msg: string) => void;
}

type RunFilter = 'all' | 'running' | 'revoir';

export function ExecutionsView({
  tickets,
  selectedTicketId,
  onSelectTicket,
  globalExecutionMode,
  onRefresh,
  isRefreshing,
  onAcceptAndLaunch,
  onIgnore,
  onRestore,
  onCancelRun,
  onResumeRun,
  onValidateLocally,
  onRequestFix,
  onOpenExternalPreview,
  onNotify,
}: ExecutionsViewProps) {
  const [filter, setFilter] = useState<RunFilter>('all');
  const [activeTab, setActiveTab] = useState<DetailTab>('activite');

  const runs = useMemo(() => tickets.filter((t) => t.hasRun), [tickets]);

  const counts = useMemo(() => {
    const running = runs.filter(
      (r) => r.status === 'En cours' || r.status === 'En file'
    ).length;
    const revoir = runs.filter((r) => r.status === 'À revoir').length;
    const validated = runs.filter((r) => r.status === 'Validé localement').length;
    const failed = runs.filter(
      (r) => r.status === 'Échec' || r.status === 'Interrompu'
    ).length;
    return {
      total: runs.length,
      running,
      revoir,
      validated,
      failed,
    };
  }, [runs]);

  const filteredRuns = useMemo(() => {
    if (filter === 'running') {
      return runs.filter((r) => r.status === 'En cours' || r.status === 'En file');
    }
    if (filter === 'revoir') {
      return runs.filter((r) => r.status === 'À revoir');
    }
    return runs;
  }, [runs, filter]);

  const selectedRun = useMemo(() => {
    return (
      filteredRuns.find((r) => r.id === selectedTicketId) ??
      runs.find((r) => r.id === selectedTicketId) ??
      filteredRuns[0] ??
      null
    );
  }, [filteredRuns, runs, selectedTicketId]);

  return (
    <main className="flex-1 px-page-margin py-gutter-xl flex flex-col gap-gutter-lg">
      {/* En-tête de page */}
      <header className="flex flex-wrap items-start justify-between gap-gutter-xl">
        <div className="flex flex-col gap-gutter-xs">
          <span className="font-mono text-mono-xs text-light-primary tracking-wider uppercase">
            JOURNAL DES EXÉCUTIONS
          </span>
          <h1 className="font-headline text-headline-lg text-light-on-surface text-balance">
            Suivre le travail
          </h1>
          <p className="font-body text-body-md text-light-on-surface-variant text-pretty">
            Observez l&apos;avancement des agents sur vos branches dédiées. Interrompez ou reprenez à tout moment.
          </p>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          disabled={isRefreshing}
          className="shrink-0 inline-flex items-center justify-center gap-gutter-sm px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-lg whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-light-primary"
        >
          <span
            className={`material-symbols-outlined text-[16px] ${
              isRefreshing ? 'animate-spin' : ''
            }`}
            aria-hidden="true"
          >
            refresh
          </span>
          <span>{isRefreshing ? 'Actualisation...' : 'Actualiser'}</span>
        </button>
      </header>

      {/* Rangée d'indicateurs */}
      <section
        aria-label="Indicateurs des exécutions"
        className="flex flex-wrap items-center justify-between gap-gutter-md px-gutter-lg py-gutter-md rounded-md bg-light-surface-container-lowest border border-light-outline-variant"
      >
        <div className="flex flex-wrap items-center gap-gutter-xl">
          <div className="flex items-center gap-gutter-sm">
            <span
              className={`inline-block w-2 h-2 rounded-full bg-status-info-fg ${
                counts.running > 0 ? 'animate-pulse' : ''
              }`}
              aria-hidden="true"
            />
            <span className="font-label text-label-lg text-light-on-surface tabular-nums">
              {counts.running} en cours
            </span>
          </div>
          <div className="flex items-center gap-gutter-sm">
            <span
              className="inline-block w-2 h-2 rounded-full bg-status-attention-fg"
              aria-hidden="true"
            />
            <span className="font-label text-label-lg text-light-on-surface tabular-nums">
              {counts.revoir} {counts.revoir > 1 ? 'résultats à revoir' : 'résultat à revoir'}
            </span>
          </div>
          <div className="flex items-center gap-gutter-sm">
            <span
              className="inline-block w-2 h-2 rounded-full bg-status-success-fg"
              aria-hidden="true"
            />
            <span className="font-label text-label-lg text-light-on-surface tabular-nums">
              {counts.validated}{' '}
              {counts.validated > 1 ? 'validés localement' : 'validé localement'}
            </span>
          </div>
          <div className="flex items-center gap-gutter-sm">
            <span
              className="inline-block w-2 h-2 rounded-full bg-status-error-fg"
              aria-hidden="true"
            />
            <span className="font-label text-label-lg text-light-on-surface tabular-nums">
              {counts.failed} {counts.failed > 1 ? 'échecs' : 'échec'}
            </span>
          </div>
        </div>
        <div className="flex items-center gap-gutter-xs text-light-primary font-label text-label-md">
          <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
            check
          </span>
          <span>Accord humain avant chaque lancement</span>
        </div>
      </section>

      {/* Mise en page deux colonnes (40% / 60%) */}
      <section
        aria-label="Suivi des exécutions"
        className="grid grid-cols-12 gap-gutter-lg items-start flex-1"
      >
        {/* Colonne gauche : Liste des tickets ayant un run */}
        <div className="col-span-12 lg:col-span-5 rounded-md bg-light-surface-container-lowest border border-light-outline-variant flex flex-col overflow-hidden">
          {/* Filtres */}
          <div className="px-gutter-lg py-gutter-md border-b border-light-outline-variant bg-light-surface-container-low flex items-center justify-between gap-gutter-sm">
            <div role="group" aria-label="Filtrer les exécutions" className="flex flex-wrap items-center gap-gutter-xs">
              <button
                type="button"
                onClick={() => setFilter('all')}
                className={`px-gutter-md py-gutter-xs rounded-sm font-label text-label-md whitespace-nowrap transition-colors duration-100 ${
                  filter === 'all'
                    ? 'bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface'
                    : 'text-light-on-surface-variant hover:bg-light-surface-container'
                }`}
              >
                Tous ({counts.total})
              </button>
              <button
                type="button"
                onClick={() => setFilter('running')}
                className={`px-gutter-md py-gutter-xs rounded-sm font-label text-label-md whitespace-nowrap transition-colors duration-100 ${
                  filter === 'running'
                    ? 'bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface'
                    : 'text-light-on-surface-variant hover:bg-light-surface-container'
                }`}
              >
                En cours ({counts.running})
              </button>
              <button
                type="button"
                onClick={() => setFilter('revoir')}
                className={`px-gutter-md py-gutter-xs rounded-sm font-label text-label-md whitespace-nowrap transition-colors duration-100 ${
                  filter === 'revoir'
                    ? 'bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface'
                    : 'text-light-on-surface-variant hover:bg-light-surface-container'
                }`}
              >
                À revoir ({counts.revoir})
              </button>
            </div>
          </div>

          {/* Liste des runs */}
          <div className="divide-y divide-light-outline-variant">
            {filteredRuns.length === 0 ? (
              <div className="p-gutter-xl text-center flex flex-col gap-gutter-xs">
                <p className="font-title text-title-sm text-light-on-surface">
                  Aucune exécution dans ce filtre
                </p>
                <p className="font-body text-body-sm text-light-on-surface-variant">
                  Modifiez le filtre ou lancez un ticket depuis Mes tickets.
                </p>
              </div>
            ) : (
              filteredRuns.map((run) => {
                const isSelected = selectedRun?.id === run.id;
                return (
                  <button
                    key={run.id}
                    type="button"
                    onClick={() => onSelectTicket(run.id)}
                    className={`w-full text-left px-gutter-lg py-gutter-md flex flex-col gap-gutter-xs transition-colors duration-100 ${
                      isSelected
                        ? 'bg-light-secondary-container/35 border-l-2 border-light-primary'
                        : 'hover:bg-light-surface-container-low'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-gutter-sm">
                      <span className="font-mono text-mono-sm text-light-on-surface font-medium">
                        {run.id}
                      </span>
                      <StatusBadge status={run.status} />
                    </div>
                    <p className="font-title text-title-sm text-light-on-surface">
                      {run.title}
                    </p>
                    <div className="flex items-center justify-between gap-gutter-sm font-body text-body-sm text-light-on-surface-variant">
                      <span>
                        <span className="font-mono text-mono-xs">{run.source}</span> ·{' '}
                        {run.executionMode}
                      </span>
                      <span className="font-mono text-mono-xs tabular-nums">
                        {formatDuration(run.durationSec)}
                      </span>
                    </div>
                    {run.status === 'En cours' && run.currentStepText && (
                      <p className="font-mono text-mono-xs text-status-info-fg truncate">
                        {run.currentStepText}
                      </p>
                    )}
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Colonne droite : Détail du run sélectionné, ouvert par défaut sur Activité */}
        <TicketDetailPanel
          ticket={selectedRun}
          activeTab={activeTab}
          onTabChange={setActiveTab}
          globalExecutionMode={globalExecutionMode}
          variant="executions"
          onAcceptAndLaunch={onAcceptAndLaunch}
          onIgnore={onIgnore}
          onRestore={onRestore}
          onCancelRun={onCancelRun}
          onResumeRun={onResumeRun}
          onValidateLocally={onValidateLocally}
          onRequestFix={onRequestFix}
          onOpenExternalPreview={onOpenExternalPreview}
          onNotify={onNotify}
        />
      </section>
    </main>
  );
}
