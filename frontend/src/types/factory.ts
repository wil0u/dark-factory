export type AppRoute = 'tickets' | 'executions' | 'configuration';

export type DetailTab = 'ticket' | 'resultat' | 'diff' | 'activite';

export type ExecutionMode = 'local' | 'podman';

/** Issue status as the backend stores it. */
export type TicketStatus =
  | 'detected'
  | 'queued'
  | 'running'
  | 'retrying'
  | 'awaiting_review'
  | 'reviewed'
  | 'ignored'
  | 'interrupted'
  | 'failed'
  | 'stale'
  | 'completed';

export interface PublicError {
  code?: string;
  message: string;
}

export interface Ticket {
  id: string;
  source_id: string;
  status: TicketStatus | string;
  run_id: string | null;
  eligible: boolean;
  routing_conflict?: boolean;
  issue: {
    identifier: string;
    title: string;
    description: string | null;
    state: string;
    labels: string[];
    priority: number | null;
    url: string | null;
    board_url: string | null;
  };
}

export interface Validation {
  command: string[];
  output: string;
  truncated?: boolean;
  exit_code: number | null;
}

export interface RunEvent {
  at: string;
  event: string;
  data?: Record<string, any>;
  command?: string[] | string;
  exit_code?: number | null;
  status?: string;
  error?: PublicError | null;
  [key: string]: unknown;
}

export interface Run {
  id: string;
  issue_id: string;
  source_id: string;
  execution_mode?: string;
  status: string;
  attempt: number;
  approved_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  error: PublicError | null;
  final_message: string;
  correction?: string;
  /** Model chosen at launch; empty when the agent used its own default. */
  model?: string | null;
  validations: Validation[];
  artifacts: { branch?: string | null; [key: string]: unknown } | null;
  workspace: { key: string; path: string; branch?: string | null } | null;
  workspace_removed?: boolean;
  pull_request?: PullRequest | null;
  events?: RunEvent[];
}

/** GET /sources/{id}/models and /profiles/{id}/models. */
export interface AgentModels {
  profile_id: string;
  default_model: string | null;
  models: { id: string; name: string; declared: boolean; announced: boolean }[];
  /** argument: passed on the command line; acp: session option; none: cannot change; unknown: not discovered. */
  selection: 'argument' | 'acp' | 'none' | 'unknown';
  agent_default: string | null;
  discovered_at: string | null;
  error: PublicError | null;
}

export interface PullRequest {
  url: string;
  number: number;
  branch: string;
  base: string;
  head_sha: string;
  published_at: string;
}

export interface FactoryState {
  demo: boolean;
  execution_mode: string;
  counts: { running: number; retrying: number };
  last_error: PublicError | null;
  sources: {
    id: string;
    user: { id: string; name?: string | null } | null;
    error: PublicError | null;
    kind?: string | null;
    remote?: string | null;
    secret?: string | null;
    /** The tracker accepts tickets created from the interface. */
    can_create?: boolean;
  }[];
}

/** Answer of POST /sources/{id}/issues. */
export interface CreatedTicket {
  ticket: Ticket;
  run: Run | null;
  /** Why the new ticket cannot be launched yet, if so. */
  warning: string | null;
}

export interface Settings {
  execution_mode: ExecutionMode;
  sources: { id: string; workflow: string; repository: string; base_ref?: string; profile?: string }[];
  profiles: {
    id: string;
    command: string[];
    models?: string[];
    default_model?: string | null;
    model_arg?: string[];
    [key: string]: unknown;
  }[];
  [key: string]: unknown;
}

export interface DiffLine {
  type: 'context' | 'del' | 'add' | 'hunk';
  content: string;
}

export interface DiffFile {
  path: string;
  additions: number;
  deletions: number;
  lines: DiffLine[];
}

export interface ActivityEntry {
  at: string;
  text: string;
  tone: 'default' | 'info' | 'success' | 'error';
}

export interface SavedSecret {
  name: string;
  exists: boolean;
  sources: string[];
}
