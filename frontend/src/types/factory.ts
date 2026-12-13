export type AppRoute = 'tickets' | 'executions' | 'configuration';

export type DetailTab = 'ticket' | 'resultat' | 'diff' | 'activite';

export type TicketStatus =
  | 'À examiner'
  | 'En file'
  | 'En cours'
  | 'À revoir'
  | 'Validé localement'
  | 'Échec'
  | 'Interrompu'
  | 'Ignoré'
  | 'À réaccepter';

export type ExecutionMode = 'local' | 'podman';

export interface CheckResult {
  id: string;
  command: string;
  passed: boolean;
  summary: string;
  output: string;
}

export interface DiffLine {
  type: 'context' | 'del' | 'add';
  content: string;
}

export interface DiffFile {
  path: string;
  additions: number;
  deletions: number;
  hunkHeader: string;
  lines: DiffLine[];
}

export interface ActivityEntry {
  id: string;
  timestamp: string;
  text: string;
  command?: string;
  tone?: 'default' | 'info' | 'success' | 'error';
}

export interface TicketReport {
  summary: string;
  changesTitle: string;
  changes: string[];
  checks: CheckResult[];
}

export interface TicketItem {
  id: string;
  title: string;
  status: TicketStatus;
  eligible: boolean;
  ineligibleReason?: string;
  source: 'qa-campaign' | 'gitlab-core' | 'azdo-team';
  boardStatus: string;
  priority: number;
  desc: string;
  labels: string[];
  branch: string;
  worktree: string;
  executionMode: 'Local' | 'Podman';
  hasRun: boolean;
  durationSec: number;
  currentStepText?: string;
  errorMsg?: string;
  report: TicketReport;
  diffFiles: DiffFile[];
  activity: ActivityEntry[];
  externalTicketUrl: string;
  externalBoardUrl: string;
}

export interface SourceConnection {
  name: 'qa-campaign' | 'gitlab-core' | 'azdo-team';
  type: 'azure-devops' | 'gitlab';
  connected: boolean;
  identity?: string;
  boards?: string[];
  errorMessage?: string;
  secretRef: string;
  lastCheckedAt?: string;
}

export interface DiagnosticCheck {
  id: string;
  label: string;
  ok: boolean;
  detail: string;
}

export interface FactoryConfig {
  executionMode: ExecutionMode;
  jsonText: string;
  sources: SourceConnection[];
  savedSecrets: Record<string, string>;
  diagnostics: DiagnosticCheck[];
}
