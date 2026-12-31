import type { SessionUpdate } from '@agentclientprotocol/sdk';

export type AppRoute = 'tickets' | 'plans' | 'executions' | 'configuration';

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

export interface AgentAuthentication {
  profile_id: string;
  status: 'authenticated' | 'required' | 'unknown' | 'missing_secret';
  message: string;
  checked_at: string;
  login_command: string | null;
  shell: string;
}

export interface Ticket {
  auto_launch_status?: { error: PublicError; next_retry_at: number | null };
  id: string;
  /** Present only on previews outside the personal queue. */
  assignment?: 'unassigned' | 'other';
  source_id: string;
  source_ids?: string[];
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
  /** For `agent_update`: the ACP session update, as the agent sent it. */
  data?: SessionUpdate;
  command?: string[] | string;
  exit_code?: number | null;
  status?: string;
  label?: string | null;
  error?: PublicError | null;
  [key: string]: unknown;
}

export type WorktreeTarget = 'folder' | 'vscode' | 'zed';

export interface StepArtifact {
  id?: string;
  entrypoint?: string;
  label: string;
  error?: string;
  sha256?: string;
  folder?: boolean;
}

export interface StepRun {
  title?: string;
  approval_id?: string | null;
  decision?: { decision: 'approve' | 'reject' | 'cancel'; comment?: string | null; at: string } | null;
  artifacts?: StepArtifact[];
  step_id: string;
  type: string;
  status: string;
  profile_id?: string;
  model?: string;
  session_id?: string;
  duration?: number;
  tokens?: { total_tokens: number };
  inputs: unknown;
  prompt?: string;
  result: unknown;
  raw_output?: string;
  logs: unknown[];
  error?: string;
}

export interface Run {
  waiting_step?: string;
  waiting_status?: string;
  workflow_id?: string;
  steps?: StepRun[];
  profile_id?: string;
  session_id?: string | null;
  trigger_labels?: string[];
  tag_cleanup?: { status: 'pending' | 'removed'; error?: PublicError; next_retry_at?: number };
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
  worktree_targets?: WorktreeTarget[];
  worktree_refreshed_at?: string;
  pull_request?: PullRequest | null;
  /** Historical reference, read only. */
  plan_id?: string | null;
  plan_version?: number | null;
  trigger?: 'manual' | 'auto';
  trigger_label?: string | null;
  events?: RunEvent[];
}

export type PlanStatus = 'generating' | 'draft' | 'validated' | 'obsolete' | 'failed';

export interface PlanVersion {
  number: number;
  content: string;
  author: 'agent' | 'operator';
  /** The operator's comments the agent answered with this version. */
  comment: string;
  /** Model the agent wrote it with; null for a version written by hand or with the agent's default. */
  model?: string | null;
  created_at: string;
}

export interface Plan {
  id: string;
  issue_id: string;
  source_id: string;
  identifier: string;
  title: string;
  status: PlanStatus | string;
  /** Model of the latest generation. */
  model?: string | null;
  versions: PlanVersion[];
  validated_version: number | null;
  validated_at: string | null;
  generation: { comment: string; model?: string | null; started_at: string } | null;
  error: PublicError | null;
  /** Last publication as a comment on the ticket. */
  published?: { version: number; validated: boolean; url: string | null; published_at: string } | null;
  created_at: string;
  updated_at: string;
  /** Activity of its generations: served by GET /plans/{id} only. */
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

export type Layout = Partial<Record<Exclude<AppRoute, 'configuration'>, number>> & {
  sidebar_closed?: boolean;
  theme?: 'system' | 'light' | 'dark';
};

export interface FactoryState {
  workflows?: string[];
  layout?: Layout;
  demo: boolean;
  execution_mode: string;
  counts: { running: number; retrying: number };
  last_error: PublicError | null;
  sources: {
    id: string;
    default_workflow?: string | null;
    user: { id: string; name?: string | null } | null;
    error: PublicError | null;
    kind?: string | null;
    remote?: string | null;
    /** Local checkout, independent of the remote board or project. */
    repository?: string | null;
    /** Optional #RRGGBB visual color assigned to this source. */
    color?: string | null;
    secret?: string | null;
    /** The tracker accepts tickets created from the interface. */
    can_create?: boolean;
    /** Explicit tags that auto-start eligible tickets of this source. */
    auto_approve_labels?: string[];
    auto_launch_rules?: AutoLaunchRule[];
    forbidden_auto_launch_tags?: string[];
    automation_error?: PublicError | null;
  }[];
}

/** An MCP server (stdio) the agent starts for its session. */
export interface McpServer {
  name: string;
  command: string;
  args?: string[];
  /** Plain values. */
  env?: Record<string, string>;
  /** Variable name -> secret reference (keyring:name or $ENV_NAME). */
  secret_env?: Record<string, string>;
}

export interface AgentProfile {
  skills?: string[];
  id: string;
  command: string[];
  prompt?: string | null;
  inherit_prompt?: boolean;
  mcp_servers?: McpServer[];
  models?: string[];
  default_model?: string | null;
  model_arg?: string[];
  [key: string]: unknown;
}

/** Answer of POST /sources/{id}/issues. */
export interface CreatedTicket {
  ticket: Ticket;
  run: Run | null;
  /** Why the new ticket cannot be launched yet, if so. */
  warning: string | null;
}

export interface Settings {
  skills?: Record<string, string>;
  workflows_yaml?: string;
  execution_mode: ExecutionMode;
  sources: {
    id: string;
    source_config: string;
    repository: string;
    base_ref?: string;
    default_workflow?: string | null;
    profile?: string;
    color?: string | null;
    auto_approve_labels?: string[];
    auto_launch_rules?: AutoLaunchRule[];
  }[];
  profiles: AgentProfile[];
  [key: string]: unknown;
}

export interface AutoLaunchRule { tag: string; profile: string | null }

export interface AcpSession {
  step_id?: string;
  run_id: string;
  session_id: string;
  date: string;
  status: string;
  profile_id: string | null;
  agent?: { name?: string; title?: string; version?: string };
  targets: ('zed' | 'zed_terminal' | 'vscode' | 'claude_code' | 'acp_id')[];
  unavailable: string | null;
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
  /** What an agent action touched: files, with the lines its edits add and remove. */
  detail?: string;
}

/** One step of the agent's own plan of work (ACP `plan` update). */
export interface AgentPlanStep {
  content: string;
  status: 'pending' | 'in_progress' | 'completed';
}

export interface SavedSecret {
  name: string;
  exists: boolean;
  sources: string[];
}
