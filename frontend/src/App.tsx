import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { DemoBanner } from './components/DemoBanner';
import { ExternalPreviewModal } from './components/ExternalPreviewModal';
import { Sidebar } from './components/Sidebar';
import {
  INITIAL_CONFIG_JSON,
  INITIAL_DIAGNOSTICS,
  INITIAL_SOURCES,
  INITIAL_TICKETS,
} from './data/initialData';
import {
  AppRoute,
  ExecutionMode,
  FactoryConfig,
  SourceConnection,
  TicketItem,
} from './types/factory';
import { formatTimeNow } from './utils/formatters';
import { ConfigurationView } from './views/ConfigurationView';
import { ExecutionsView } from './views/ExecutionsView';
import { TicketsView } from './views/TicketsView';

const STORAGE_KEY = 'dark_factory_demo_state_v1';

interface PersistedState {
  tickets: TicketItem[];
  config: FactoryConfig;
}

function loadInitialState(): PersistedState {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as PersistedState;
      if (Array.isArray(parsed.tickets) && parsed.config) {
        return parsed;
      }
    }
  } catch {
    // Ignore invalid storage
  }
  return {
    tickets: INITIAL_TICKETS,
    config: {
      executionMode: 'local',
      jsonText: INITIAL_CONFIG_JSON,
      sources: INITIAL_SOURCES,
      savedSecrets: {
        'azdo-qa': 'configured',
        'gitlab-personal': 'configured',
      },
      diagnostics: INITIAL_DIAGNOSTICS,
    },
  };
}

export default function App() {
  const initialState = useMemo(() => loadInitialState(), []);

  const [activeRoute, setActiveRoute] = useState<AppRoute>('tickets');
  const [tickets, setTickets] = useState<TicketItem[]>(initialState.tickets);
  const [config, setConfig] = useState<FactoryConfig>(initialState.config);

  const [selectedTicketId, setSelectedTicketId] = useState<string>('ADO-648');
  const [selectedRunId, setSelectedRunId] = useState<string>('ADO-651');
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const [isRefreshing, setIsRefreshing] = useState(false);
  const [verifyingSource, setVerifyingSource] =
    useState<SourceConnection['name'] | null>(null);
  const [isRunningDiagnostics, setIsRunningDiagnostics] = useState(false);

  const [externalPreview, setExternalPreview] = useState<{
    kind: 'ticket' | 'board';
    ticket: TicketItem;
  } | null>(null);

  const [toastMessage, setToastMessage] = useState<string | null>(null);
  const toastTimerRef = useRef<number | null>(null);
  const runTimersRef = useRef<Record<string, number[]>>({});

  const showToast = useCallback((message: string) => {
    setToastMessage(message);
    if (toastTimerRef.current) {
      window.clearTimeout(toastTimerRef.current);
    }
    toastTimerRef.current = window.setTimeout(() => {
      setToastMessage(null);
    }, 3200);
  }, []);

  // Persist state in localStorage
  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ tickets, config }));
    } catch {
      // Ignore quota issues
    }
  }, [tickets, config]);

  // Update document title per view
  useEffect(() => {
    const titles: Record<AppRoute, string> = {
      tickets: 'Mes tickets — Dark Factory',
      executions: 'Exécutions — Dark Factory',
      configuration: 'Configuration — Dark Factory',
    };
    document.title = titles[activeRoute];
  }, [activeRoute]);

  // Live 1s timer for any running execution
  useEffect(() => {
    const interval = window.setInterval(() => {
      setTickets((prev) => {
        let changed = false;
        const next = prev.map((t) => {
          if (t.status === 'En cours') {
            changed = true;
            return { ...t, durationSec: t.durationSec + 1 };
          }
          return t;
        });
        return changed ? next : prev;
      });
    }, 1000);
    return () => window.clearInterval(interval);
  }, []);

  // Cleanup active simulation timers on unmount
  useEffect(() => {
    return () => {
      Object.values(runTimersRef.current).forEach((ids) =>
        ids.forEach((id) => window.clearTimeout(id))
      );
    };
  }, []);

  const clearTicketTimers = useCallback((ticketId: string) => {
    const existing = runTimersRef.current[ticketId];
    if (existing) {
      existing.forEach((id) => window.clearTimeout(id));
      delete runTimersRef.current[ticketId];
    }
  }, []);

  const scheduleDeterministicRun = useCallback(
    (ticketId: string, modeLabel: 'Local' | 'Podman', customNote?: string) => {
      clearTicketTimers(ticketId);
      const timers: number[] = [];

      const appendActivity = (
        text: string,
        tone: 'default' | 'info' | 'success' | 'error' = 'default',
        command?: string,
        stepPreview?: string
      ) => {
        setTickets((prev) =>
          prev.map((t) => {
            if (t.id !== ticketId || t.status !== 'En cours') return t;
            return {
              ...t,
              currentStepText: stepPreview ?? t.currentStepText,
              activity: [
                ...t.activity,
                {
                  id: `${ticketId}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
                  timestamp: formatTimeNow(),
                  text,
                  tone,
                  command,
                },
              ],
            };
          })
        );
      };

      timers.push(
        window.setTimeout(() => {
          appendActivity(
            customNote
              ? `Reprise suite au retour : « ${customNote} »`
              : `Agent démarré (${modeLabel === 'Podman' ? 'conteneur Podman' : 'worktree local'})`,
            'default',
            undefined,
            `↳ Agent démarré (${modeLabel})`
          );
        }, 1200)
      );

      timers.push(
        window.setTimeout(() => {
          appendActivity(
            'Terminal',
            'info',
            'npm test -- --run',
            '↳ Terminal · npm test -- --run'
          );
        }, 2800)
      );

      timers.push(
        window.setTimeout(() => {
          appendActivity(
            '✓ Suite de tests validée (100%)',
            'success',
            undefined,
            '↳ Validations terminées'
          );
        }, 4500)
      );

      timers.push(
        window.setTimeout(() => {
          setTickets((prev) =>
            prev.map((t) => {
              if (t.id !== ticketId || t.status !== 'En cours') return t;
              return {
                ...t,
                status: 'À revoir',
                currentStepText: undefined,
                errorMsg: undefined,
                report: {
                  ...t.report,
                  checks:
                    t.report.checks.length > 0
                      ? t.report.checks.map((c) => ({
                          ...c,
                          passed: true,
                          summary: 'Tous réussis',
                        }))
                      : [
                          {
                            id: `chk-${ticketId}`,
                            command: 'npm test -- --run',
                            passed: true,
                            summary: '12 réussis',
                            output: '12 passed in 0.78s',
                          },
                        ],
                },
                activity: [
                  ...t.activity,
                  {
                    id: `${ticketId}-done-${Date.now()}`,
                    timestamp: formatTimeNow(),
                    text: 'Exécution terminée · Prêt pour relecture humaine',
                    tone: 'success',
                  },
                ],
              };
            })
          );
          showToast(`${ticketId} : exécution terminée, résultat prêt à revoir`);
        }, 6200)
      );

      runTimersRef.current[ticketId] = timers;
    },
    [clearTicketTimers, showToast]
  );

  const handleAcceptAndLaunch = useCallback(
    (ticketId: string) => {
      const modeLabel: 'Local' | 'Podman' =
        config.executionMode === 'podman' ? 'Podman' : 'Local';

      setTickets((prev) =>
        prev.map((t) => {
          if (t.id !== ticketId) return t;
          return {
            ...t,
            status: 'En cours',
            hasRun: true,
            executionMode: modeLabel,
            durationSec: 0,
            currentStepText: `↳ Préparation du worktree ${t.worktree}`,
            activity: [
              ...t.activity,
              {
                id: `${ticketId}-start-${Date.now()}`,
                timestamp: formatTimeNow(),
                text: `Préparation du worktree ${t.worktree}`,
              },
            ],
          };
        })
      );
      setSelectedRunId(ticketId);
      showToast(`Exécution lancée pour ${ticketId} (${modeLabel})`);
      scheduleDeterministicRun(ticketId, modeLabel);
    },
    [config.executionMode, scheduleDeterministicRun, showToast]
  );

  const handleCancelRun = useCallback(
    (ticketId: string) => {
      clearTicketTimers(ticketId);
      setTickets((prev) =>
        prev.map((t) => {
          if (t.id !== ticketId) return t;
          return {
            ...t,
            status: 'Interrompu',
            currentStepText: undefined,
            errorMsg: "Exécution interrompue manuellement par l'utilisateur.",
            activity: [
              ...t.activity,
              {
                id: `${ticketId}-cancel-${Date.now()}`,
                timestamp: formatTimeNow(),
                text: "Exécution annulée par l'utilisateur",
                tone: 'error',
              },
            ],
          };
        })
      );
      showToast(`Exécution annulée pour ${ticketId}`);
    },
    [clearTicketTimers, showToast]
  );

  const handleResumeRun = useCallback(
    (ticketId: string) => {
      const modeLabel: 'Local' | 'Podman' =
        config.executionMode === 'podman' ? 'Podman' : 'Local';

      setTickets((prev) =>
        prev.map((t) => {
          if (t.id !== ticketId) return t;
          return {
            ...t,
            status: 'En cours',
            hasRun: true,
            executionMode: modeLabel,
            errorMsg: undefined,
            currentStepText: '↳ Reprise de la session sur le worktree',
            activity: [
              ...t.activity,
              {
                id: `${ticketId}-resume-${Date.now()}`,
                timestamp: formatTimeNow(),
                text: 'Reprise de l’exécution demandée',
                tone: 'info',
              },
            ],
          };
        })
      );
      setSelectedRunId(ticketId);
      showToast(`Reprise de l'exécution pour ${ticketId}`);
      scheduleDeterministicRun(ticketId, modeLabel);
    },
    [config.executionMode, scheduleDeterministicRun, showToast]
  );

  const handleIgnore = useCallback(
    (ticketId: string) => {
      clearTicketTimers(ticketId);
      setTickets((prev) =>
        prev.map((t) =>
          t.id === ticketId
            ? {
                ...t,
                status: 'Ignoré',
                activity: [
                  ...t.activity,
                  {
                    id: `${ticketId}-ignore-${Date.now()}`,
                    timestamp: formatTimeNow(),
                    text: 'Ticket ignoré manuellement',
                  },
                ],
              }
            : t
        )
      );
      showToast(`${ticketId} marqué comme ignoré`);
    },
    [clearTicketTimers, showToast]
  );

  const handleRestore = useCallback(
    (ticketId: string) => {
      setTickets((prev) =>
        prev.map((t) =>
          t.id === ticketId
            ? {
                ...t,
                status: 'À examiner',
                activity: [
                  ...t.activity,
                  {
                    id: `${ticketId}-restore-${Date.now()}`,
                    timestamp: formatTimeNow(),
                    text: 'Ticket remis dans la file À examiner',
                  },
                ],
              }
            : t
        )
      );
      showToast(`${ticketId} remis à examiner`);
    },
    [showToast]
  );

  const handleValidateLocally = useCallback(
    (ticketId: string) => {
      setTickets((prev) =>
        prev.map((t) =>
          t.id === ticketId
            ? {
                ...t,
                status: 'Validé localement',
                activity: [
                  ...t.activity,
                  {
                    id: `${ticketId}-validate-${Date.now()}`,
                    timestamp: formatTimeNow(),
                    text: 'Validé localement par l’utilisateur',
                    tone: 'success',
                  },
                ],
              }
            : t
        )
      );
      showToast(`${ticketId} validé localement — branche prête`);
    },
    [showToast]
  );

  const handleRequestFix = useCallback(
    (ticketId: string, feedback: string) => {
      const modeLabel: 'Local' | 'Podman' =
        config.executionMode === 'podman' ? 'Podman' : 'Local';

      setTickets((prev) =>
        prev.map((t) =>
          t.id === ticketId
            ? {
                ...t,
                status: 'En cours',
                hasRun: true,
                executionMode: modeLabel,
                currentStepText: '↳ Prise en compte de la correction demandée',
                activity: [
                  ...t.activity,
                  {
                    id: `${ticketId}-fix-${Date.now()}`,
                    timestamp: formatTimeNow(),
                    text: `Correction demandée : « ${feedback} »`,
                    tone: 'info',
                  },
                ],
              }
            : t
        )
      );
      setSelectedRunId(ticketId);
      showToast(`Correction envoyée à l'agent pour ${ticketId}`);
      scheduleDeterministicRun(ticketId, modeLabel, feedback);
    },
    [config.executionMode, scheduleDeterministicRun, showToast]
  );

  const handleRefresh = useCallback(() => {
    setIsRefreshing(true);
    window.setTimeout(() => {
      setIsRefreshing(false);
      showToast('Boards et file locale actualisés');
    }, 550);
  }, [showToast]);

  const handleChangeMode = useCallback(
    (mode: ExecutionMode) => {
      setConfig((prev) => {
        let nextJson = prev.jsonText;
        try {
          const parsed = JSON.parse(prev.jsonText);
          parsed.executionMode = mode;
          nextJson = JSON.stringify(parsed, null, 2);
        } catch {
          // ignore
        }
        return {
          ...prev,
          executionMode: mode,
          jsonText: nextJson,
        };
      });
      showToast(
        mode === 'podman'
          ? 'Mode Isolé — Podman activé'
          : 'Mode Local — worktrees Git activé'
      );
    },
    [showToast]
  );

  const handleSaveJson = useCallback(
    (jsonText: string): { ok: boolean; error?: string } => {
      try {
        const parsed = JSON.parse(jsonText);
        const parsedMode: ExecutionMode =
          parsed.executionMode === 'podman' ? 'podman' : 'local';
        setConfig((prev) => ({
          ...prev,
          executionMode: parsedMode,
          jsonText,
        }));
        showToast('Configuration JSON enregistrée');
        return { ok: true };
      } catch (err) {
        return {
          ok: false,
          error:
            err instanceof Error
              ? `Erreur de syntaxe JSON : ${err.message}`
              : 'Erreur de syntaxe JSON.',
        };
      }
    },
    [showToast]
  );

  const handleSaveSecret = useCallback(
    (name: string, value: string) => {
      setConfig((prev) => ({
        ...prev,
        savedSecrets: {
          ...prev.savedSecrets,
          [name]: value ? 'configured' : 'empty',
        },
      }));
      showToast(`Secret enregistré dans keyring:${name}`);
    },
    [showToast]
  );

  const handleVerifySource = useCallback(
    (sourceName: SourceConnection['name']) => {
      setVerifyingSource(sourceName);
      window.setTimeout(() => {
        setConfig((prev) => {
          const hasAzdoTeamSecret = Boolean(prev.savedSecrets['azdo-team']);
          const nextSources = prev.sources.map((src) => {
            if (src.name !== sourceName) return src;
            if (src.name === 'azdo-team' && !hasAzdoTeamSecret) {
              return {
                ...src,
                connected: false,
                errorMessage: "Échec d'authentification : jeton expiré",
              };
            }
            if (src.name === 'azdo-team' && hasAzdoTeamSecret) {
              return {
                ...src,
                connected: true,
                identity: 'm.dupont@acme.fr',
                boards: ['Core-Backlog', 'Team-Sprint'],
                errorMessage: undefined,
              };
            }
            return {
              ...src,
              connected: true,
            };
          });
          return {
            ...prev,
            sources: nextSources,
          };
        });
        setVerifyingSource(null);
        showToast(`Vérification terminée pour ${sourceName}`);
      }, 650);
    },
    [showToast]
  );

  const handleRunDiagnostics = useCallback(() => {
    setIsRunningDiagnostics(true);
    window.setTimeout(() => {
      setConfig((prev) => ({
        ...prev,
        diagnostics: prev.diagnostics.map((d) =>
          d.id === 'podman' && prev.executionMode === 'podman'
            ? { ...d, label: 'Podman installé', ok: true, detail: 'podman version 5.2.1' }
            : d
        ),
      }));
      setIsRunningDiagnostics(false);
      showToast('Diagnostic environnement terminé');
    }, 650);
  }, [showToast]);

  const runningCount = useMemo(
    () =>
      tickets.filter((t) => t.status === 'En cours' || t.status === 'En file').length,
    [tickets]
  );

  return (
    <div className="min-h-screen flex bg-light-surface text-light-on-surface">
      <Sidebar
        activeRoute={activeRoute}
        onNavigate={setActiveRoute}
        ticketCount={tickets.length}
        runningCount={runningCount}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
      />

      <div className="flex-1 min-w-0 flex flex-col">
        <DemoBanner
          sources={config.sources}
          onOpenMobileMenu={() => setMobileMenuOpen(true)}
          onGoToConfiguration={() => setActiveRoute('configuration')}
        />

        {activeRoute === 'tickets' && (
          <TicketsView
            tickets={tickets}
            selectedTicketId={selectedTicketId}
            onSelectTicket={setSelectedTicketId}
            globalExecutionMode={config.executionMode}
            onRefresh={handleRefresh}
            isRefreshing={isRefreshing}
            onAcceptAndLaunch={handleAcceptAndLaunch}
            onIgnore={handleIgnore}
            onRestore={handleRestore}
            onCancelRun={handleCancelRun}
            onResumeRun={handleResumeRun}
            onValidateLocally={handleValidateLocally}
            onRequestFix={handleRequestFix}
            onOpenExternalPreview={(kind, ticket) =>
              setExternalPreview({ kind, ticket })
            }
            onNotify={showToast}
          />
        )}

        {activeRoute === 'executions' && (
          <ExecutionsView
            tickets={tickets}
            selectedTicketId={selectedRunId}
            onSelectTicket={setSelectedRunId}
            globalExecutionMode={config.executionMode}
            onRefresh={handleRefresh}
            isRefreshing={isRefreshing}
            onAcceptAndLaunch={handleAcceptAndLaunch}
            onIgnore={handleIgnore}
            onRestore={handleRestore}
            onCancelRun={handleCancelRun}
            onResumeRun={handleResumeRun}
            onValidateLocally={handleValidateLocally}
            onRequestFix={handleRequestFix}
            onOpenExternalPreview={(kind, ticket) =>
              setExternalPreview({ kind, ticket })
            }
            onNotify={showToast}
          />
        )}

        {activeRoute === 'configuration' && (
          <ConfigurationView
            config={config}
            onChangeMode={handleChangeMode}
            onSaveJson={handleSaveJson}
            onVerifySource={handleVerifySource}
            onSaveSecret={handleSaveSecret}
            onRunDiagnostics={handleRunDiagnostics}
            isRunningDiagnostics={isRunningDiagnostics}
            verifyingSource={verifyingSource}
            onRefresh={handleRefresh}
            isRefreshing={isRefreshing}
          />
        )}
      </div>

      <ExternalPreviewModal
        preview={externalPreview}
        onClose={() => setExternalPreview(null)}
      />

      {toastMessage && (
        <div
          role="status"
          aria-live="polite"
          className="fixed bottom-4 right-4 z-50 px-gutter-lg py-gutter-sm rounded bg-light-inverse-surface text-light-inverse-on-surface font-label text-label-md border border-light-outline-variant shadow-sm flex items-center gap-gutter-sm"
        >
          <span className="material-symbols-outlined text-[16px] text-light-inverse-primary" aria-hidden="true">
            check_circle
          </span>
          <span>{toastMessage}</span>
        </div>
      )}
    </div>
  );
}
