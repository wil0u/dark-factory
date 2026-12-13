import { useEffect, useState } from 'react';
import { DetailTab, ExecutionMode, TicketItem } from '../types/factory';
import {
  buildCommitsContent,
  buildPatchContent,
  downloadTextFile,
  formatDuration,
} from '../utils/formatters';
import { StatusBadge } from './StatusBadge';

interface TicketDetailPanelProps {
  ticket: TicketItem | null;
  activeTab: DetailTab;
  onTabChange: (tab: DetailTab) => void;
  globalExecutionMode: ExecutionMode;
  variant: 'tickets' | 'executions';
  onAcceptAndLaunch: (ticketId: string) => void;
  onIgnore: (ticketId: string) => void;
  onRestore: (ticketId: string) => void;
  onCancelRun: (ticketId: string) => void;
  onResumeRun: (ticketId: string) => void;
  onValidateLocally: (ticketId: string) => void;
  onRequestFix: (ticketId: string, feedback: string) => void;
  onOpenExternalPreview: (kind: 'ticket' | 'board', ticket: TicketItem) => void;
  onNotify: (message: string) => void;
}

const TABS: { id: DetailTab; label: string }[] = [
  { id: 'ticket', label: 'Ticket' },
  { id: 'resultat', label: 'Résultat' },
  { id: 'diff', label: 'Diff' },
  { id: 'activite', label: 'Activité' },
];

export function TicketDetailPanel({
  ticket,
  activeTab,
  onTabChange,
  globalExecutionMode,
  variant,
  onAcceptAndLaunch,
  onIgnore,
  onRestore,
  onCancelRun,
  onResumeRun,
  onValidateLocally,
  onRequestFix,
  onOpenExternalPreview,
  onNotify,
}: TicketDetailPanelProps) {
  const [selectedFileIndex, setSelectedFileIndex] = useState(0);
  const [correctionText, setCorrectionText] = useState('');

  useEffect(() => {
    setSelectedFileIndex(0);
    setCorrectionText('');
  }, [ticket?.id]);

  if (!ticket) {
    return (
      <div className="col-span-12 lg:col-span-7 rounded-md bg-light-surface-container-lowest border border-light-outline-variant p-gutter-xl flex flex-col items-center justify-center min-h-[420px] text-center gap-gutter-sm">
        <span className="material-symbols-outlined text-[28px] text-light-on-surface-variant" aria-hidden="true">
          inbox
        </span>
        <p className="font-headline text-headline-sm text-light-on-surface">
          Aucun élément sélectionné
        </p>
        <p className="font-body text-body-sm text-light-on-surface-variant max-w-sm">
          Sélectionnez un ticket dans la liste de gauche ou modifiez votre filtre pour afficher les détails.
        </p>
      </div>
    );
  }

  const effectiveMode =
    variant === 'executions' || ticket.hasRun
      ? ticket.executionMode
      : globalExecutionMode === 'podman'
        ? 'Podman'
        : 'Local';

  const modeBannerText =
    effectiveMode === 'Podman'
      ? "Mode Podman : l'agent s'exécute dans un conteneur isolé sur le worktree dédié."
      : "Mode local : l'agent agit sur votre machine. Accepter la tâche autorise ses demandes ponctuelles de permission.";

  const metaLine =
    variant === 'executions'
      ? `${ticket.source} · ${ticket.boardStatus} · Priorité ${ticket.priority} · Mode ${effectiveMode} · ${formatDuration(ticket.durationSec)}`
      : `${ticket.source} · ${ticket.boardStatus} · Priorité ${ticket.priority}`;

  const activeDiffFile = ticket.diffFiles[selectedFileIndex] ?? ticket.diffFiles[0] ?? null;

  const handleExportPatch = () => {
    const patch = buildPatchContent(ticket);
    downloadTextFile(`${ticket.id.toLowerCase()}.patch`, patch);
    onNotify(`Patch exporté : ${ticket.id.toLowerCase()}.patch`);
  };

  const handleExportCommits = () => {
    const commits = buildCommitsContent(ticket);
    downloadTextFile(`${ticket.id.toLowerCase()}-commits.mbox`, commits);
    onNotify(`Commits exportés : ${ticket.id.toLowerCase()}-commits.mbox`);
  };

  const handleRequestFixSubmit = () => {
    const trimmed = correctionText.trim();
    if (!trimmed) return;
    onRequestFix(ticket.id, trimmed);
    setCorrectionText('');
  };

  return (
    <div className="col-span-12 lg:col-span-7 rounded-md bg-light-surface-container-lowest border border-light-outline-variant flex flex-col overflow-hidden">
      {/* En-tête du ticket */}
      <div className="p-gutter-xl border-b border-light-outline-variant flex flex-col gap-gutter-md">
        <div className="flex flex-wrap items-start justify-between gap-gutter-md">
          <div className="flex flex-col gap-gutter-xs min-w-0 flex-1">
            <div className="flex items-center gap-gutter-sm">
              <span className="font-mono text-mono-md text-light-on-surface font-medium">
                {ticket.id}
              </span>
              <StatusBadge status={ticket.status} />
            </div>
            <h2 className="font-headline text-headline-md text-light-on-surface">
              {ticket.title}
            </h2>
            <p className="font-body text-body-sm text-light-on-surface-variant tabular-nums">
              {metaLine}
            </p>
          </div>

          <div className="flex items-center gap-gutter-sm shrink-0">
            <button
              type="button"
              onClick={() => onOpenExternalPreview('ticket', ticket)}
              className="inline-flex items-center justify-center gap-gutter-xs px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-light-primary"
            >
              <span>Ouvrir le ticket ↗</span>
            </button>
            <button
              type="button"
              onClick={() => onOpenExternalPreview('board', ticket)}
              className="inline-flex items-center justify-center gap-gutter-xs px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-light-primary"
            >
              <span>Ouvrir le board ↗</span>
            </button>
          </div>
        </div>

        {/* Bandeau mode d'exécution */}
        <div
          role="region"
          aria-label="Information mode d'exécution"
          className="flex items-start gap-gutter-md px-gutter-md py-gutter-sm rounded border border-light-outline-variant bg-light-surface-container-low text-light-on-surface"
        >
          <span
            className="material-symbols-outlined text-[18px] text-light-primary mt-0.5 shrink-0"
            aria-hidden="true"
          >
            info
          </span>
          <p className="font-body text-body-sm text-light-on-surface-variant">
            {modeBannerText}
          </p>
        </div>
      </div>

      {/* 4 Onglets : Ticket, Résultat, Diff, Activité */}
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
                  <span>{tab.label}</span>
                </button>
              );
            })}
          </div>

          {/* Panneau Ticket */}
          {activeTab === 'ticket' && (
            <div
              role="tabpanel"
              id="panel-ticket"
              aria-labelledby="tab-ticket"
              tabIndex={0}
              className="py-gutter-lg flex flex-col gap-gutter-lg"
            >
              <div className="flex flex-col gap-gutter-sm">
                <h3 className="font-title text-title-sm text-light-on-surface">
                  Description
                </h3>
                <p className="font-body text-body-md text-light-on-surface-variant max-w-prose whitespace-pre-line text-pretty">
                  {ticket.desc}
                </p>
              </div>

              <div className="flex flex-col gap-gutter-sm">
                <h3 className="font-title text-title-sm text-light-on-surface">
                  Labels
                </h3>
                <div className="flex flex-wrap items-center gap-gutter-xs">
                  {ticket.labels.map((label) => (
                    <span
                      key={label}
                      className="px-gutter-sm py-0.5 rounded-full bg-light-surface-container text-light-on-surface-variant font-label text-label-sm"
                    >
                      {label}
                    </span>
                  ))}
                </div>
              </div>
            </div>
          )}

          {/* Panneau Résultat */}
          {activeTab === 'resultat' && (
            <div
              role="tabpanel"
              id="panel-resultat"
              aria-labelledby="tab-resultat"
              tabIndex={0}
              className="py-gutter-lg flex flex-col gap-gutter-lg"
            >
              <div className="flex flex-col gap-gutter-md">
                <h3 className="font-headline text-headline-sm text-light-on-surface">
                  Compte rendu de l&apos;agent
                </h3>
                <div className="flex flex-col gap-gutter-md font-body text-body-md text-light-on-surface max-w-prose">
                  <p className="text-pretty">{ticket.report.summary}</p>
                  {ticket.report.changes.length > 0 && (
                    <div className="flex flex-col gap-gutter-xs">
                      <h4 className="font-title text-title-sm text-light-on-surface">
                        {ticket.report.changesTitle}
                      </h4>
                      <ul className="list-disc pl-gutter-lg flex flex-col gap-gutter-xs text-light-on-surface-variant">
                        {ticket.report.changes.map((item, idx) => (
                          <li key={idx}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              </div>

              <div className="p-gutter-md rounded bg-light-surface-container-low border border-light-outline-variant grid grid-cols-1 gap-gutter-xs">
                <div className="flex items-center gap-gutter-sm font-body text-body-sm text-light-on-surface-variant">
                  <span>Mode d&apos;exécution :</span>
                  <span className="font-mono text-mono-xs text-light-on-surface">
                    {effectiveMode === 'Podman' ? 'Podman' : 'Mode local'}
                  </span>
                </div>
                <div className="flex items-center gap-gutter-sm font-body text-body-sm text-light-on-surface-variant">
                  <span>Branche :</span>
                  <span className="font-mono text-mono-xs text-light-on-surface">
                    {ticket.branch}
                  </span>
                </div>
                <div className="flex items-center gap-gutter-sm font-body text-body-sm text-light-on-surface-variant">
                  <span>Worktree :</span>
                  <span className="font-mono text-mono-xs text-light-on-surface">
                    {ticket.worktree}
                  </span>
                </div>
              </div>

              {ticket.report.checks.length > 0 && (
                <div className="flex flex-col gap-gutter-sm">
                  <h4 className="font-title text-title-sm text-light-on-surface">
                    Validations automatiques
                  </h4>
                  <div className="flex flex-col gap-gutter-sm">
                    {ticket.report.checks.map((chk) => (
                      <details
                        key={chk.id}
                        className="rounded border border-light-outline-variant bg-light-surface-container-lowest"
                      >
                        <summary
                          className={`px-gutter-md py-gutter-sm cursor-pointer flex items-center justify-between font-mono text-mono-sm ${
                            chk.passed ? 'text-status-success-fg' : 'text-status-error-fg'
                          }`}
                        >
                          <span>
                            {chk.passed ? '✓' : '✕'} {chk.command}
                          </span>
                          <span className="font-body text-body-sm text-light-on-surface-variant">
                            {chk.summary}
                          </span>
                        </summary>
                        <pre className="px-gutter-md py-gutter-sm border-t border-light-outline-variant bg-light-surface-container-low font-mono text-mono-xs text-light-on-surface overflow-x-auto">
                          {chk.output}
                        </pre>
                      </details>
                    ))}
                  </div>
                </div>
              )}

              <p className="font-body text-body-sm text-light-on-surface-variant">
                Un résultat disponible reste à vérifier par un humain.
              </p>
            </div>
          )}

          {/* Panneau Diff */}
          {activeTab === 'diff' && (
            <div
              role="tabpanel"
              id="panel-diff"
              aria-labelledby="tab-diff"
              tabIndex={0}
              className="py-gutter-lg flex flex-col gap-gutter-md"
            >
              <div className="flex flex-wrap items-center justify-between gap-gutter-md">
                <h3 className="font-headline text-headline-sm text-light-on-surface">
                  Changements proposés
                </h3>
                <div className="flex items-center gap-gutter-sm">
                  <button
                    type="button"
                    onClick={handleExportPatch}
                    disabled={ticket.diffFiles.length === 0}
                    className="inline-flex items-center justify-center px-gutter-md py-gutter-xs rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 disabled:opacity-45 disabled:cursor-not-allowed"
                  >
                    Exporter le patch
                  </button>
                  <button
                    type="button"
                    onClick={handleExportCommits}
                    disabled={ticket.diffFiles.length === 0}
                    className="inline-flex items-center justify-center px-gutter-md py-gutter-xs rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 disabled:opacity-45 disabled:cursor-not-allowed"
                  >
                    Exporter les commits
                  </button>
                </div>
              </div>

              {ticket.diffFiles.length === 0 ? (
                <div className="p-gutter-lg rounded border border-light-outline-variant bg-light-surface-container-low text-center">
                  <p className="font-body text-body-sm text-light-on-surface-variant">
                    Aucun changement généré pour ce ticket pour le moment.
                  </p>
                </div>
              ) : (
                <>
                  {/* Liste des fichiers modifiés */}
                  <div className="p-gutter-sm rounded border border-light-outline-variant bg-light-surface-container-low flex flex-col gap-gutter-xs">
                    {ticket.diffFiles.map((file, idx) => {
                      const isActive = idx === selectedFileIndex;
                      return (
                        <button
                          key={file.path}
                          type="button"
                          onClick={() => setSelectedFileIndex(idx)}
                          className={`w-full flex items-center justify-between px-gutter-sm py-gutter-xs rounded-sm font-mono text-mono-xs text-left transition-colors duration-100 ${
                            isActive
                              ? 'bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface'
                              : 'hover:bg-light-surface-container text-light-on-surface'
                          }`}
                        >
                          <span className="truncate">{file.path}</span>
                          <span className="text-light-on-surface-variant tabular-nums shrink-0 ml-2">
                            +{file.additions} -{file.deletions}
                          </span>
                        </button>
                      );
                    })}
                  </div>

                  {/* Diff unifié */}
                  {activeDiffFile && (
                    <div className="rounded border border-light-outline-variant overflow-hidden">
                      <div className="px-gutter-md py-gutter-sm bg-light-surface-container-low border-b border-light-outline-variant flex items-center justify-between">
                        <span className="font-mono text-mono-xs text-light-on-surface">
                          {activeDiffFile.path}
                        </span>
                        <span className="font-mono text-mono-xs text-light-on-surface-variant tabular-nums">
                          {activeDiffFile.hunkHeader}
                        </span>
                      </div>
                      <div className="bg-light-surface-container-lowest font-mono text-mono-xs overflow-x-auto divide-y divide-light-surface-container">
                        {activeDiffFile.lines.map((line, i) => {
                          const rowClass =
                            line.type === 'del'
                              ? 'bg-status-error-bg text-status-error-fg'
                              : line.type === 'add'
                                ? 'bg-status-success-bg text-status-success-fg'
                                : 'text-light-on-surface-variant';
                          return (
                            <div
                              key={i}
                              className={`px-gutter-md py-0.5 whitespace-pre ${rowClass}`}
                            >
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

          {/* Panneau Activité */}
          {activeTab === 'activite' && (
            <div
              role="tabpanel"
              id="panel-activite"
              aria-labelledby="tab-activite"
              tabIndex={0}
              className="py-gutter-lg flex flex-col gap-gutter-md"
            >
              <div className="flex items-center justify-between gap-gutter-md">
                <h3 className="font-headline text-headline-sm text-light-on-surface">
                  Journal de l&apos;exécution
                </h3>
                {ticket.hasRun && (
                  <span className="font-mono text-mono-xs text-light-on-surface-variant tabular-nums">
                    Durée : {formatDuration(ticket.durationSec)}
                  </span>
                )}
              </div>
              <ol className="flex flex-col gap-gutter-sm border-l border-light-outline-variant pl-gutter-md">
                {ticket.activity.map((entry) => {
                  const textToneClass =
                    entry.tone === 'success'
                      ? 'font-mono text-mono-xs text-status-success-fg'
                      : entry.tone === 'error'
                        ? 'font-mono text-mono-xs text-status-error-fg'
                        : entry.tone === 'info'
                          ? 'font-body text-body-sm text-status-info-fg'
                          : 'font-body text-body-sm text-light-on-surface';

                  return (
                    <li key={entry.id} className="flex items-baseline gap-gutter-md">
                      <span className="font-mono text-mono-xs text-light-on-surface-variant tabular-nums shrink-0">
                        {entry.timestamp}
                      </span>
                      <span className={textToneClass}>
                        {entry.command ? (
                          <>
                            {entry.text} ·{' '}
                            <span className="font-mono text-mono-xs text-light-on-surface-variant">
                              {entry.command}
                            </span>
                          </>
                        ) : (
                          entry.text
                        )}
                      </span>
                    </li>
                  );
                })}
              </ol>
            </div>
          )}
        </div>
      </div>

      {/* Zone d'actions en bas, toujours visible */}
      <div
        id="detail-actions"
        className="px-gutter-xl py-gutter-md border-t border-light-outline-variant bg-light-surface-container-low flex flex-col gap-gutter-md"
      >
        {(ticket.status === 'À examiner' || ticket.status === 'À réaccepter') && (
          <div className="flex flex-wrap items-center justify-between gap-gutter-md">
            <span className="font-body text-body-sm text-light-on-surface-variant">
              {ticket.eligible
                ? "L'agent créera la branche dédiée et attendra votre relecture."
                : ticket.ineligibleReason ||
                  'Ce ticket ne remplit pas les conditions de lancement du workflow'}
            </span>
            <div className="flex items-center gap-gutter-sm shrink-0">
              <button
                type="button"
                onClick={() => onIgnore(ticket.id)}
                className="inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-lg whitespace-nowrap hover:bg-light-surface-container transition-colors duration-100"
              >
                Ignorer
              </button>
              <button
                type="button"
                disabled={!ticket.eligible}
                onClick={() => onAcceptAndLaunch(ticket.id)}
                className={`inline-flex items-center justify-center px-gutter-lg py-gutter-sm rounded bg-light-primary text-light-on-primary font-label text-label-lg whitespace-nowrap transition-colors duration-100 ${
                  ticket.eligible
                    ? 'hover:bg-light-primary-container'
                    : 'opacity-45 cursor-not-allowed'
                }`}
              >
                Accepter et lancer →
              </button>
            </div>
          </div>
        )}

        {ticket.status === 'Ignoré' && (
          <div className="flex flex-wrap items-center justify-between gap-gutter-md">
            <span className="font-body text-body-sm text-light-on-surface-variant">
              Ce ticket a été ignoré localement.
            </span>
            <button
              type="button"
              onClick={() => onRestore(ticket.id)}
              className="inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-lg whitespace-nowrap hover:bg-light-surface-container transition-colors duration-100"
            >
              Remettre à examiner
            </button>
          </div>
        )}

        {(ticket.status === 'Échec' || ticket.status === 'Interrompu') && (
          <>
            <div className="p-gutter-md rounded bg-light-error-container text-light-on-error-container font-body text-body-sm">
              {ticket.errorMsg || "L'exécution s'est arrêtée avant la fin du workflow."}
            </div>
            <div className="flex items-center justify-end gap-gutter-sm">
              <button
                type="button"
                onClick={() => onIgnore(ticket.id)}
                className="inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-lg whitespace-nowrap hover:bg-light-surface-container transition-colors duration-100"
              >
                Ignorer
              </button>
              <button
                type="button"
                onClick={() => onResumeRun(ticket.id)}
                className="inline-flex items-center justify-center px-gutter-lg py-gutter-sm rounded bg-light-primary text-light-on-primary font-label text-label-lg whitespace-nowrap hover:bg-light-primary-container transition-colors duration-100"
              >
                Reprendre →
              </button>
            </div>
          </>
        )}

        {(ticket.status === 'En file' || ticket.status === 'En cours') && (
          <div className="flex flex-wrap items-center justify-between gap-gutter-md">
            <span className="font-body text-body-sm text-light-on-surface-variant">
              Exécution active dans{' '}
              <span className="font-mono text-mono-xs text-light-on-surface">
                {ticket.branch}
              </span>
            </span>
            <button
              type="button"
              onClick={() => onCancelRun(ticket.id)}
              className="inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-error border border-light-outline-variant font-label text-label-lg whitespace-nowrap hover:bg-light-surface-container transition-colors duration-100"
            >
              Annuler l&apos;exécution
            </button>
          </div>
        )}

        {ticket.status === 'À revoir' && (
          <div className="flex flex-col sm:flex-row sm:items-end gap-gutter-md">
            <div className="flex-1 flex flex-col gap-gutter-xs">
              <label
                htmlFor="correction-input"
                className="font-label text-label-sm text-light-on-surface-variant"
              >
                Correction souhaitée
              </label>
              <textarea
                id="correction-input"
                rows={2}
                value={correctionText}
                onChange={(e) => setCorrectionText(e.target.value)}
                placeholder="Précisez la correction attendue..."
                className="w-full rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-md py-gutter-xs font-body text-body-sm text-light-on-surface placeholder:text-light-on-surface-variant focus:border-light-primary focus:outline-none"
              />
            </div>
            <div className="flex items-center gap-gutter-sm shrink-0">
              <button
                type="button"
                disabled={correctionText.trim().length === 0}
                onClick={handleRequestFixSubmit}
                className={`inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-lg whitespace-nowrap transition-colors duration-100 ${
                  correctionText.trim().length === 0
                    ? 'opacity-45 cursor-not-allowed'
                    : 'hover:bg-light-surface-container'
                }`}
              >
                Demander une correction
              </button>
              <button
                type="button"
                onClick={() => onValidateLocally(ticket.id)}
                className="inline-flex items-center justify-center px-gutter-lg py-gutter-sm rounded bg-light-primary text-light-on-primary font-label text-label-lg whitespace-nowrap hover:bg-light-primary-container transition-colors duration-100"
              >
                Valider localement ✓
              </button>
            </div>
          </div>
        )}

        {ticket.status === 'Validé localement' && (
          <div className="flex flex-wrap items-center justify-between gap-gutter-md">
            <div className="flex flex-col gap-gutter-xs">
              <span className="font-label text-label-lg text-status-success-fg">
                Résultat validé — branche prête à être poussée
              </span>
              <span className="font-mono text-mono-xs text-light-on-surface-variant">
                {ticket.branch}
              </span>
            </div>
            <div className="flex items-center gap-gutter-sm shrink-0">
              <button
                type="button"
                onClick={handleExportPatch}
                className="inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md whitespace-nowrap hover:bg-light-surface-container transition-colors duration-100"
              >
                Exporter le patch
              </button>
              <button
                type="button"
                onClick={handleExportCommits}
                className="inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md whitespace-nowrap hover:bg-light-surface-container transition-colors duration-100"
              >
                Exporter les commits
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
