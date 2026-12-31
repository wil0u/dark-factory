import { useEffect, useState, type ReactNode } from 'react';
import { api } from '../api';
import type { Settings } from '../types/factory';
import { pickUnusedSourceColor } from '../utils/sourceColors';
import { Icon } from './Icon';
import { ExcelFilePreview, type Columns } from './ExcelFilePreview';
import { MicrosoftSignIn } from './MicrosoftSignIn';
import { WorkflowPicker } from './ModelPicker';
import { SourceColorPicker } from './SourceColorPicker';

type Kind = 'github' | 'gitlab' | 'azure_devops' | 'm365_excel' | 'm365_list' | 'excel_file';
const MICROSOFT: Kind[] = ['m365_excel', 'm365_list'];
/** Sources whose tickets are rows or items: their columns are named in the form. */
const TABLES: Kind[] = [...MICROSOFT, 'excel_file'];
/** Sources whose states are the user's own values, not fixed by the tracker. */
const FREE_STATES: Kind[] = ['azure_devops', ...TABLES];

export type BuiltInAgentId = 'claude' | 'antigravity' | 'dcode';

export const BUILTIN_AGENTS: Record<
  BuiltInAgentId,
  {
    label: string;
    profile: {
      id: BuiltInAgentId;
      image: string;
      command: string[];
      secret_env: Record<string, string>;
      memory_mb: number;
      cpus: number;
      pids: number;
    };
  }
> = {
  claude: {
    label: 'Claude (claude-agent-acp)',
    profile: {
      id: 'claude',
      image: 'localhost/dark-factory-claude:0.1.0',
      command: ['claude-agent-acp'],
      secret_env: {},
      memory_mb: 4096,
      cpus: 2,
      pids: 512,
    },
  },
  antigravity: {
    label: 'Antigravity — Gemini (agy acp)',
    profile: {
      id: 'antigravity',
      image: 'localhost/dark-factory-antigravity:0.1.0',
      command: ['agy', 'acp'],
      secret_env: {},
      memory_mb: 4096,
      cpus: 2,
      pids: 512,
    },
  },
  dcode: {
    label: 'dcode',
    profile: {
      id: 'dcode',
      image: 'localhost/dark-factory-dcode:0.1.0',
      command: ['dcode', '--acp'],
      secret_env: {},
      memory_mb: 4096,
      cpus: 2,
      pids: 512,
    },
  },
};

export function agentOptions(profiles: Settings['profiles'] = [], current?: string) {
  const items: { id: string; label: string }[] = (Object.keys(BUILTIN_AGENTS) as BuiltInAgentId[]).map((id) => ({
    id,
    label: BUILTIN_AGENTS[id].label,
  }));
  const seen = new Set(items.map((item) => item.id));
  for (const profile of profiles) {
    if (!seen.has(profile.id)) {
      items.push({ id: profile.id, label: profile.id });
      seen.add(profile.id);
    }
  }
  if (current && !seen.has(current)) {
    items.push({ id: current, label: current });
  }
  return items;
}

interface CheckResult {
  user: { id: string; name?: string | null };
  boards: { id: string; name: string }[];
  issues: number;
  dispatchable: number;
}

type Status =
  | { type: 'idle' }
  | { type: 'busy'; action: 'check' | 'save' }
  | { type: 'checked'; result: CheckResult }
  | { type: 'error'; message: string };

const KINDS: Record<Kind, { label: string; filter: string; filterHint: string; token: string; tokenHint: string }> = {
  github: {
    label: 'GitHub (issues)',
    filter: 'Labels lançables',
    filterHint: 'Optionnel. Vide : toute issue ouverte qui vous est assignée.',
    token: 'github',
    tokenHint:
      'Un token par source, fine-grained, limité à ce seul dépôt : Issues en lecture, ou en lecture et écriture pour créer des tickets ; pour créer les PR, Contents et Pull requests en lecture et écriture.',
  },
  gitlab: {
    label: 'GitLab (board)',
    filter: 'Colonnes actives',
    filterHint: 'Optionnel. Labels des colonnes du board ; vide : toutes.',
    token: 'gitlab',
    tokenHint: 'Un token par source : token de projet ou personnel, read_api et read_user ; api pour créer des tickets.',
  },
  azure_devops: {
    label: 'Azure DevOps (board)',
    filter: 'Colonnes actives',
    filterHint: 'Optionnel. Noms des colonnes du board ; vide : toutes.',
    token: 'azure',
    tokenHint: 'Limitez le jeton à l’organisation. La lecture (vso.work) suffit pour consulter les tickets. La création et le retrait des tags automatiques demandent aussi l’écriture (vso.work_write).',
  },
  m365_excel: {
    label: 'Excel (Microsoft 365)',
    filter: 'Tags lançables',
    filterHint: 'Optionnel. Valeurs de la colonne des tags ; vide : toute ligne dans un état actif.',
    token: 'm365',
    tokenHint: 'Rempli par « Se connecter à Microsoft 365 » : le jeton de votre compte, jamais affiché.',
  },
  m365_list: {
    label: 'Liste SharePoint',
    filter: 'Tags lançables',
    filterHint: 'Optionnel. Valeurs de la colonne des tags ; vide : tout élément dans un état actif.',
    token: 'm365',
    tokenHint: 'Rempli par « Se connecter à Microsoft 365 » : le jeton de votre compte, jamais affiché.',
  },
  excel_file: {
    label: 'Excel (fichier local, OneDrive)',
    filter: 'Tags lançables',
    filterHint: 'Optionnel. Valeurs de la colonne des tags ; vide : toute ligne dans un état actif.',
    token: '',
    tokenHint: '',
  },
};

export const inputClass =
  'rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-md py-gutter-sm font-mono text-mono-sm text-light-on-surface focus:border-light-primary focus:outline-none';
/** Technical values: no automatic capitalization or correction (macOS turns "dev" into "Dev"). */
export const technicalInput = { autoCapitalize: 'off', autoCorrect: 'off', autoComplete: 'off', spellCheck: false } as const;
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
const list = (value: string) =>
  value
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean);

/** Accepts "owner/name" or a pasted GitHub URL. */
export function githubRepository(value: string) {
  const text = value.trim().replace(/\.git$/, '').replace(/\/+$/, '');
  const match = text.match(/^(?:https?:\/\/[^/]+\/|git@[^:]+:)?([^/\s]+\/[^/\s]+)$/);
  return match ? match[1] : text;
}

/** A source id derived from the repository: letters, digits, - and _. */
export function sourceId(value: string) {
  const last = value.trim().replace(/\/+$/, '').split('/').pop() || '';
  return last.replace(/\.git$/, '').replace(/[^a-zA-Z0-9_-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 64);
}

export function Field({ id, label, hint, children }: { id: string; label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-gutter-xs">
      <label htmlFor={id} className="font-label text-label-md text-light-on-surface">
        {label}
      </label>
      {children}
      {hint && <span className="font-body text-body-sm text-light-on-surface-variant">{hint}</span>}
    </div>
  );
}

export function AddSourceForm({
  workflows,
  existingSources,
  profiles,
  onCreated,
  onCancel,
}: {
  workflows?: string[];
  profiles?: Settings['profiles'];
  existingSources?: { id: string; color?: string | null }[];
  onCreated: (settings: Settings) => void;
  onCancel: () => void;
}) {
  const [kind, setKind] = useState<Kind>('github');
  const [remote, setRemote] = useState('');
  const [url, setUrl] = useState('');
  const [project, setProject] = useState('');
  const [team, setTeam] = useState('');
  const [board, setBoard] = useState('');
  const [backlog, setBacklog] = useState('Microsoft.RequirementCategory');
  const [activeStates, setActiveStates] = useState('');
  const [terminalStates, setTerminalStates] = useState('');
  const [workItemType, setWorkItemType] = useState('');
  const [areaPath, setAreaPath] = useState('');
  const [iterationPath, setIterationPath] = useState('');
  const [filter, setFilter] = useState('');
  // Microsoft 365: the app registered in Entra ID, where the tickets are, and which columns hold what.
  const [tenant, setTenant] = useState('organizations');
  const [clientId, setClientId] = useState('');
  const [site, setSite] = useState('');
  const [file, setFile] = useState('');
  const [table, setTable] = useState('');
  const [msList, setMsList] = useState('');
  // Local Excel file: its path on this computer, and who "I" am in its assignee column.
  const [path, setPath] = useState('');
  const [me, setMe] = useState('');
  const [headerRow, setHeaderRow] = useState('');
  const [columns, setColumns] = useState<Columns>({ id: 'ID', title: 'Titre', state: 'Statut', description: 'Description', labels: '', assignee: '' });
  const setColumn = (role: keyof typeof columns, value: string) => setColumns((current) => ({ ...current, [role]: value }));
  const [autoApproveLabels, setAutoApproveLabels] = useState('');
  const [repository, setRepository] = useState('');
  const [baseRef, setBaseRef] = useState('HEAD');
  const [id, setId] = useState('');
  const [idEdited, setIdEdited] = useState(false);
  const [defaultWorkflow, setDefaultWorkflow] = useState('');
  const [agent, setAgent] = useState('claude');
  const agents = agentOptions(profiles);
  const [color, setColor] = useState(() => pickUnusedSourceColor(existingSources));
  const [customTokenName, setCustomTokenName] = useState<string | null>(null);
  const [tokenSaved, setTokenSaved] = useState<boolean | null>(null);
  // A Microsoft 365 sign-in saves the secret itself: a vault check answered later must not undo it.
  const [signedInAs, setSignedInAs] = useState<string | null>(null);
  const [token, setToken] = useState('');
  const [status, setStatus] = useState<Status>({ type: 'idle' });

  const spec = KINDS[kind];
  // One secret per source by default, named after it, unless the user picks another name.
  // A local file is read without any secret.
  const needsSecret = kind !== 'excel_file';
  const tokenName = needsSecret ? (customTokenName ?? (id.trim() ? `${spec.token}-${id.trim()}` : '')) : '';
  const validTokenName = /^[A-Za-z0-9_.-]{1,100}$/.test(tokenName);

  useEffect(() => {
    setTokenSaved(null);
    if (!validTokenName) return;
    let current = true;
    const timer = window.setTimeout(() => {
      api<{ exists: boolean }>(`/secrets/${encodeURIComponent(tokenName)}`)
        .then((result) => current && setTokenSaved(result.exists))
        .catch(() => current && setTokenSaved(null));
    }, 250);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [tokenName, validTokenName]);
  const secretSaved = signedInAs !== null && signedInAs === tokenName ? true : tokenSaved;
  const changed = () => status.type !== 'busy' && setStatus({ type: 'idle' });

  const chooseKind = (value: Kind) => {
    if (value === 'gitlab' && !url) setUrl('https://gitlab.com');
    // SharePoint always knows the title column by its internal name, whatever the site's language.
    if (value === 'm365_list' && columns.title === 'Titre') setColumn('title', 'Title');
    if (value !== 'm365_list' && columns.title === 'Title') setColumn('title', 'Titre');
    setKind(value);
  };

  const updateRemote = (value: string) => {
    setRemote(value);
    if (!idEdited) setId(sourceId(githubRepository(value)));
  };

  const microsoftProvider = () =>
    Object.fromEntries(
      (
        [
          ['tenant', tenant],
          ['client_id', clientId],
          ['site', site],
          ...(kind === 'm365_excel'
            ? [
                ['file', file],
                ['table', table],
                ['id_column', columns.id],
              ]
            : [['list', msList]]),
          ['title_column', columns.title],
          ['state_column', columns.state],
          ['description_column', columns.description],
          ['labels_column', columns.labels],
          ['assignee_column', columns.assignee],
        ] as [string, string][]
      )
        .map(([key, value]) => [key, value.trim()])
        .filter(([, value]) => value)
    );

  const fileProvider = () =>
    Object.fromEntries(
      (
        [
          ['path', path],
          ['table', table],
          ['header_row', headerRow],
          ['id_column', columns.id],
          ['title_column', columns.title],
          ['state_column', columns.state],
          ['description_column', columns.description],
          ['labels_column', columns.labels],
          ['assignee_column', columns.assignee],
          ['me', columns.assignee.trim() ? me : ''],
        ] as [string, string][]
      )
        .map(([key, value]) => [key, value.trim()])
        .filter(([, value]) => value)
    );

  const draft = () => {
    const provider: Record<string, string> = kind === 'excel_file'
      ? fileProvider()
      : MICROSOFT.includes(kind)
      ? microsoftProvider()
      : kind === 'github'
        ? { repository: githubRepository(remote) }
        : kind === 'gitlab'
          ? { url, project, board_id: board }
          : {
              url,
              project,
              team,
              board_id: board,
              backlog_id: backlog,
              // Optional: where tickets created from the interface go.
              ...Object.fromEntries(
                (
                  [
                    ['work_item_type', workItemType],
                    ['area_path', areaPath],
                    ['iteration_path', iterationPath],
                  ] as const
                )
                  .map(([key, value]) => [key, value.trim()])
                  .filter(([, value]) => value)
              ),
            };
    return {
      id: id.trim(),
      kind,
      repository: repository.trim(),
      base_ref: baseRef.trim() || 'HEAD',
      agent,
      default_workflow: defaultWorkflow || undefined,
      token_name: needsSecret ? tokenName.trim() : null,
      token: needsSecret ? token || null : null,
      provider,
      active_states: FREE_STATES.includes(kind) ? list(activeStates) : [],
      terminal_states: FREE_STATES.includes(kind) ? list(terminalStates) : [],
      active_filter: list(filter),
      color,
      auto_approve_labels: list(autoApproveLabels),
    };
  };

  const check = async () => {
    setStatus({ type: 'busy', action: 'check' });
    try {
      setStatus({ type: 'checked', result: await api<CheckResult>('/sources/check', 'POST', draft()) });
    } catch (e) {
      setStatus({ type: 'error', message: message(e) });
    }
  };

  const save = async () => {
    setStatus({ type: 'busy', action: 'save' });
    try {
      const settings = await api<Settings>('/sources', 'POST', draft());
      setToken('');
      onCreated(settings);
    } catch (e) {
      setStatus({ type: 'error', message: message(e) });
    }
  };

  const busy = status.type === 'busy';
  const conflictingTags = kind === 'azure_devops' ? [] : list(autoApproveLabels).filter(tag =>
    list(filter).some(active => active.trim().toLowerCase() === tag.trim().toLowerCase()));
  const clientReady = /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/.test(clientId.trim());
  const pathReady = /^(\/|[A-Za-z]:[\\/]|\\\\|~\/).+\.xls[xm]$/i.test(path.trim());
  const remoteReady =
    kind === 'excel_file'
      ? pathReady && (!columns.assignee.trim() || Boolean(me.trim()))
      : kind === 'm365_excel'
      ? clientReady && Boolean(file.trim() && table.trim())
      : kind === 'm365_list'
        ? clientReady && Boolean(msList.trim() && (msList.trim().startsWith('https://') || site.trim()))
        : kind === 'github'
      ? /^[^/\s]+\/[^/\s]+$/.test(githubRepository(remote))
      : Boolean(url.trim() && project.trim() && board.trim() && (kind === 'gitlab' || (team.trim() && backlog.trim())));
  // What is still missing, said in words: a greyed-out button alone does not tell what to fill in.
  const checkMissing: string[] = [];
  const need = (missing: boolean, what: string, into = checkMissing) => missing && into.push(what);
  if (kind === 'github') need(!remoteReady, 'le dépôt GitHub (propriétaire/nom)');
  if (kind === 'gitlab' || kind === 'azure_devops') {
    need(!url.trim(), kind === 'gitlab' ? "l'URL GitLab" : "l'URL de l'organisation");
    need(!project.trim(), 'le projet');
    if (kind === 'azure_devops') need(!team.trim(), "l'équipe");
    need(!board.trim(), 'le board');
    if (kind === 'azure_devops') need(!backlog.trim(), 'le backlog');
  }
  if (MICROSOFT.includes(kind)) {
    need(!clientReady, "l'ID d'application (client), au format 00000000-0000-0000-0000-000000000000");
    if (kind === 'm365_excel') {
      need(!file.trim(), 'le fichier Excel');
      need(!table.trim(), 'le tableau');
    } else need(!(msList.trim() && (msList.trim().startsWith('https://') || site.trim())), "l'adresse de la liste (ou son nom et le site)");
  }
  if (kind === 'excel_file') {
    need(!pathReady, 'le chemin complet du fichier .xlsx');
    if (pathReady) {
      need(!columns.id.trim(), 'la colonne ID');
      need(!columns.title.trim(), 'la colonne titre');
      need(!columns.state.trim(), 'la colonne statut');
      need(Boolean(columns.assignee.trim()) && !me.trim(), 'votre nom ou e-mail dans la colonne responsable');
    }
  }
  if (TABLES.includes(kind)) {
    need(!list(activeStates).length, 'au moins un état actif');
    need(!list(terminalStates).length, 'au moins un état terminal');
  }
  if (needsSecret) need(!validTokenName, 'le nom du secret');
  const saveMissing = [...checkMissing];
  if (kind === 'azure_devops') {
    need(!list(activeStates).length, 'au moins un état actif', saveMissing);
    need(!list(terminalStates).length, 'au moins un état terminal', saveMissing);
  }
  need(!id.trim(), 'le nom de la source', saveMissing);
  need(!repository.trim(), 'le dossier local du dépôt', saveMissing);
  if (needsSecret && validTokenName)
    need(!(token || secretSaved), MICROSOFT.includes(kind) ? 'la connexion à Microsoft 365' : 'le token', saveMissing);
  const ready = !conflictingTags.length && remoteReady && saveMissing.length === 0;
  const canCheck = remoteReady && checkMissing.length === 0;

  return (
    <form
      aria-label="Ajouter une source"
      onSubmit={(e) => {
        e.preventDefault();
        if (ready && !busy) save();
      }}
      onChange={changed}
      className="rounded border border-light-outline-variant bg-light-surface-container-low p-gutter-lg flex flex-col gap-gutter-lg"
    >
      <div className="flex items-center justify-between gap-gutter-md">
        <h3 className="font-title text-title-sm text-light-on-surface">Ajouter une source</h3>
        <button
          type="button"
          onClick={onCancel}
          className="font-label text-label-md text-light-on-surface-variant hover:text-light-on-surface"
        >
          Annuler
        </button>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-gutter-md">
        <Field id="source-kind" label="Type de source">
          <select id="source-kind" value={kind} onChange={(e) => chooseKind(e.target.value as Kind)} className={inputClass}>
            {(Object.keys(KINDS) as Kind[]).map((value) => (
              <option key={value} value={value}>
                {KINDS[value].label}
              </option>
            ))}
          </select>
        </Field>

        {TABLES.includes(kind) ? (
          <>
            {kind === 'excel_file' && (
              <>
                <Field id="source-path" label="Fichier Excel sur ce poste" hint="Chemin complet du fichier synchronisé par OneDrive (clic droit › Copier en tant que chemin d'accès, ou ⌥ Copier sur Mac). Lu seulement, jamais modifié.">
                  <input {...technicalInput} id="source-path" value={path} placeholder="C:\Users\moi\OneDrive - Société\Backlog\tickets.xlsx" onChange={(e) => {
                    const value = e.target.value.replace(/^"(.*)"$/, '$1');
                    setPath(value);
                    setHeaderRow('');
                    if (!idEdited) setId(sourceId(value.split(/[\\/]/).pop()?.replace(/\.xls[xm]$/i, '') || ''));
                  }} className={inputClass} />
                </Field>
                <Field id="source-table" label="Tableau ou feuille" hint="Optionnel. Nom du tableau Excel ou de la feuille ; vide : le seul tableau du fichier, sinon la première feuille.">
                  <input {...technicalInput} id="source-table" value={table} onChange={(e) => { setTable(e.target.value); setHeaderRow(''); }} className={inputClass} />
                </Field>
                <Field id="source-column-id" label="Colonne ID" hint="Un identifiant unique par ligne, rempli par l'équipe.">
                  <input {...technicalInput} id="source-column-id" value={columns.id} onChange={(e) => setColumn('id', e.target.value)} className={inputClass} />
                </Field>
                <ExcelFilePreview
                  path={path}
                  ready={pathReady}
                  table={table}
                  onTable={(value) => {
                    setTable(value);
                    setHeaderRow('');
                  }}
                  headerRow={headerRow}
                  onHeaderRow={(value) => {
                    setHeaderRow(value);
                    changed();
                  }}
                  columns={columns}
                  onColumns={(changes) => setColumns((current) => ({ ...current, ...changes }))}
                  activeStates={activeStates}
                  terminalStates={terminalStates}
                  onStates={(active, terminal) => {
                    setActiveStates(active);
                    setTerminalStates(terminal);
                  }}
                  agent={agent}
                  agentLabel={agents.find(option => option.id === agent)?.label ?? agent}
                />
              </>
            )}
            {MICROSOFT.includes(kind) && (
              <>
            <Field id="source-client-id" label="ID d'application (client)" hint="Application Entra ID avec « Autoriser les flux de clients publics » et la permission déléguée Sites.ReadWrite.All.">
              <input {...technicalInput} id="source-client-id" value={clientId} placeholder="00000000-0000-0000-0000-000000000000" onChange={(e) => setClientId(e.target.value)} className={inputClass} />
            </Field>
            <Field id="source-tenant" label="Tenant" hint="ID ou domaine du tenant, ex. contoso.com ; organizations : tout compte professionnel.">
              <input {...technicalInput} id="source-tenant" value={tenant} onChange={(e) => setTenant(e.target.value)} className={inputClass} />
            </Field>
            {kind === 'm365_excel' ? (
              <>
                <Field id="source-file" label="Fichier Excel" hint="Le lien du fichier (Partager › Copier le lien), ou son chemin dans la bibliothèque du site.">
                  <input {...technicalInput} id="source-file" value={file} placeholder="https://contoso.sharepoint.com/:x:/r/sites/…" onChange={(e) => {
                    setFile(e.target.value);
                    if (!idEdited) setId(sourceId(e.target.value.split('?')[0].replace(/\.xlsx$/i, '')));
                  }} className={inputClass} />
                </Field>
                <Field id="source-site" label="Site SharePoint" hint="Seulement avec un chemin. Vide : votre OneDrive.">
                  <input {...technicalInput} id="source-site" value={site} placeholder="https://contoso.sharepoint.com/sites/equipe" onChange={(e) => setSite(e.target.value)} className={inputClass} />
                </Field>
                <Field id="source-table" label="Tableau" hint="Nom du tableau Excel (Création de tableau › Nom du tableau), ex. Tickets.">
                  <input {...technicalInput} id="source-table" value={table} onChange={(e) => setTable(e.target.value)} className={inputClass} />
                </Field>
                <Field id="source-column-id" label="Colonne ID" hint="Un identifiant unique par ligne, rempli par l'équipe.">
                  <input {...technicalInput} id="source-column-id" value={columns.id} onChange={(e) => setColumn('id', e.target.value)} className={inputClass} />
                </Field>
              </>
            ) : (
              <>
                <Field id="source-list" label="Liste" hint="L'adresse de la liste, ou son nom avec le site ci-contre.">
                  <input {...technicalInput} id="source-list" value={msList} placeholder="https://contoso.sharepoint.com/sites/equipe/Lists/Backlog" onChange={(e) => {
                    setMsList(e.target.value);
                    if (!idEdited) setId(sourceId(e.target.value.replace(/\/AllItems\.aspx.*$/i, '')));
                  }} className={inputClass} />
                </Field>
                <Field id="source-site" label="Site SharePoint" hint="Seulement si la liste est donnée par son nom.">
                  <input {...technicalInput} id="source-site" value={site} placeholder="https://contoso.sharepoint.com/sites/equipe" onChange={(e) => setSite(e.target.value)} className={inputClass} />
                </Field>
              </>
            )}
              </>
            )}
            <Field id="source-column-title" label="Colonne titre">
              <input {...technicalInput} id="source-column-title" value={columns.title} onChange={(e) => setColumn('title', e.target.value)} className={inputClass} />
            </Field>
            <Field id="source-column-state" label="Colonne état">
              <input {...technicalInput} id="source-column-state" value={columns.state} onChange={(e) => setColumn('state', e.target.value)} className={inputClass} />
            </Field>
            <Field id="source-column-description" label="Colonne description" hint="Optionnelle.">
              <input {...technicalInput} id="source-column-description" value={columns.description} onChange={(e) => setColumn('description', e.target.value)} className={inputClass} />
            </Field>
            <Field id="source-column-labels" label="Colonne tags" hint="Optionnelle. Valeurs séparées par des virgules, ou choix multiple.">
              <input {...technicalInput} id="source-column-labels" value={columns.labels} onChange={(e) => setColumn('labels', e.target.value)} className={inputClass} />
            </Field>
            <Field id="source-column-assignee" label="Colonne responsable" hint="Optionnelle. Vide : tous les tickets sont les vôtres. Sinon, votre e-mail ou nom (Excel), ou une colonne Personne (SharePoint).">
              <input {...technicalInput} id="source-column-assignee" value={columns.assignee} onChange={(e) => setColumn('assignee', e.target.value)} className={inputClass} />
            </Field>
            {kind === 'excel_file' && columns.assignee.trim() && (
              <Field id="source-me" label="Vous, dans la colonne responsable" hint="Votre nom ou e-mail tel qu'il est écrit dans le fichier ; plusieurs, séparés par des virgules.">
                <input {...technicalInput} id="source-me" value={me} placeholder="Ada Lovelace, ada@contoso.com" onChange={(e) => setMe(e.target.value)} className={inputClass} />
              </Field>
            )}
            <Field id="source-active-states" label="États actifs" hint="Valeurs de la colonne état, séparées par des virgules, ex. : À faire, En cours.">
              <input {...technicalInput} id="source-active-states" value={activeStates} onChange={(e) => setActiveStates(e.target.value)} className={inputClass} />
            </Field>
            <Field id="source-terminal-states" label="États terminaux" hint="Ex. : Terminé, Abandonné.">
              <input {...technicalInput} id="source-terminal-states" value={terminalStates} onChange={(e) => setTerminalStates(e.target.value)} className={inputClass} />
            </Field>
          </>
        ) : kind === 'github' ? (
          <Field id="source-remote" label="Dépôt GitHub" hint="propriétaire/nom, ou l'URL du dépôt.">
            <input {...technicalInput}
              id="source-remote"
              value={remote}
              placeholder="sourceopendata/source-ci"
              onChange={(e) => updateRemote(e.target.value)}
              className={inputClass}
            />
          </Field>
        ) : (
          <Field id="source-url" label={kind === 'gitlab' ? 'URL GitLab' : "URL de l'organisation"}>
            <input {...technicalInput}
              id="source-url"
              value={url}
              placeholder={kind === 'gitlab' ? 'https://gitlab.com' : 'https://dev.azure.com/mon-organisation'}
              onChange={(e) => setUrl(e.target.value)}
              className={inputClass}
            />
          </Field>
        )}

        {(kind === 'gitlab' || kind === 'azure_devops') && (
          <>
            <Field id="source-project" label={kind === 'gitlab' ? 'Projet (groupe/projet)' : 'Projet'}>
              <input {...technicalInput}
                id="source-project"
                value={project}
                onChange={(e) => {
                  setProject(e.target.value);
                  if (!idEdited) setId(sourceId(e.target.value));
                }}
                className={inputClass}
              />
            </Field>
            {kind === 'azure_devops' && (
              <Field id="source-team" label="Équipe">
                <input {...technicalInput} id="source-team" value={team} onChange={(e) => setTeam(e.target.value)} className={inputClass} />
              </Field>
            )}
            <Field id="source-board" label={kind === 'gitlab' ? 'Identifiant du board' : 'Board'}>
              <input {...technicalInput} id="source-board" value={board} onChange={(e) => setBoard(e.target.value)} className={inputClass} />
            </Field>
            {kind === 'azure_devops' && (
              <>
                <Field id="source-backlog" label="Backlog" hint="Microsoft.RequirementCategory inclut aussi les bugs de l’équipe, même si Azure les suit séparément.">
                  <input {...technicalInput} id="source-backlog" value={backlog} onChange={(e) => setBacklog(e.target.value)} className={inputClass} />
                </Field>
                <Field id="source-active-states" label="États actifs" hint="Séparés par des virgules, ex. : New, Active.">
                  <input {...technicalInput} id="source-active-states" value={activeStates} onChange={(e) => setActiveStates(e.target.value)} className={inputClass} />
                </Field>
                <Field id="source-terminal-states" label="États terminaux" hint="Ex. : Closed, Removed.">
                  <input {...technicalInput} id="source-terminal-states" value={terminalStates} onChange={(e) => setTerminalStates(e.target.value)} className={inputClass} />
                </Field>
                <Field id="source-work-item-type" label="Type des tickets créés" hint="Optionnel. Défaut : premier type du backlog, ex. User Story.">
                  <input {...technicalInput} id="source-work-item-type" value={workItemType} onChange={(e) => setWorkItemType(e.target.value)} className={inputClass} />
                </Field>
                <Field id="source-area-path" label="Zone des tickets créés" hint="Optionnel. Défaut : zone de l'équipe.">
                  <input {...technicalInput} id="source-area-path" value={areaPath} placeholder="Projet\Équipe" onChange={(e) => setAreaPath(e.target.value)} className={inputClass} />
                </Field>
                <Field id="source-iteration-path" label="Itération des tickets créés" hint="Optionnel. Défaut : celle du projet.">
                  <input {...technicalInput} id="source-iteration-path" value={iterationPath} placeholder="Projet\Sprint 12" onChange={(e) => setIterationPath(e.target.value)} className={inputClass} />
                </Field>
              </>
            )}
          </>
        )}

        <Field id="source-filter" label={spec.filter} hint={spec.filterHint}>
          <input {...technicalInput} id="source-filter" value={filter} placeholder="ready, dark-factory" onChange={(e) => setFilter(e.target.value)} className={inputClass} />
        </Field>
        <Field
          id="source-auto-approve-labels"
          label="Tags de démarrage automatique"
          hint="Optionnel, séparés par des virgules (ex. : agent-ready). Vide : déclenchement manuel uniquement. Un ticket éligible qui vous est assigné et porte un de ces tags démarre sans action manuelle."
        >
          <input
            {...technicalInput}
            id="source-auto-approve-labels"
            value={autoApproveLabels}
            placeholder="agent-ready"
            onChange={(e) => setAutoApproveLabels(e.target.value)}
            className={inputClass}
          />
        </Field>

        {conflictingTags.length > 0 && <p role="alert" className="text-status-error-fg">
          Un tag ajouté automatiquement ou nécessaire à l’éligibilité ne peut pas déclencher une exécution : {conflictingTags.join(', ')}.
        </p>}
        {list(autoApproveLabels).length > 0 && <p>Les tickets déjà tagués et éligibles pourront démarrer immédiatement après l’enregistrement.</p>}
        <Field id="source-repository" label="Dossier local du dépôt" hint="Chemin absolu du clone Git où l'agent travaillera.">
          <input {...technicalInput}
            id="source-repository"
            value={repository}
            placeholder="/Users/moi/projets/mon-app"
            onChange={(e) => setRepository(e.target.value)}
            className={inputClass}
          />
        </Field>
        <Field id="source-base-ref" label="Branche de base" hint="Point de départ de chaque tâche, ex. : main, dev.">
          <input {...technicalInput} id="source-base-ref" value={baseRef} onChange={(e) => setBaseRef(e.target.value)} className={inputClass} />
        </Field>

        {!!workflows?.length && <div className="flex flex-col gap-gutter-xs">
          <span>Lancement par défaut</span>
          <WorkflowPicker workflows={workflows} value={defaultWorkflow} onChange={setDefaultWorkflow}
            label="Lancement par défaut" disabled={false} />
        </div>}
        <Field id="source-agent" label={defaultWorkflow ? "Agent pour un lancement direct" : "Agent"}>
          <select id="source-agent" value={agent} onChange={(e) => setAgent(e.target.value)} className={inputClass}>
            {agents.map(({ id, label }) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
        </Field>
        <Field id="source-id" label="Nom de la source" hint="Lettres, chiffres, - et _.">
          <input {...technicalInput}
            id="source-id"
            value={id}
            onChange={(e) => {
              setId(e.target.value);
              setIdEdited(true);
            }}
            className={inputClass}
          />
        </Field>

        {needsSecret && (<>
        <Field id="source-token-name" label="Nom du secret" hint={spec.tokenHint}>
          <input {...technicalInput}
            id="source-token-name"
            value={tokenName}
            onChange={(e) => setCustomTokenName(e.target.value)}
            className={inputClass}
          />
          {validTokenName && secretSaved !== null && (
            <span
              role="note"
              className={`font-body text-body-sm ${secretSaved ? 'text-status-success-fg' : 'text-light-on-surface-variant'}`}
            >
              {secretSaved
                ? '✓ Déjà enregistré dans le coffre : laissez Token vide pour le garder, ou collez-en un nouveau pour le remplacer.'
                : MICROSOFT.includes(kind)
                  ? 'Nouveau secret : connectez-vous à Microsoft 365 ci-contre.'
                  : 'Nouveau secret : collez le token ci-contre.'}
            </span>
          )}
        </Field>
        {MICROSOFT.includes(kind) ? (
          <Field id="source-token" label="Compte Microsoft 365" hint="Votre compte : Dark Factory lit et modifie ce que vous pouvez lire et modifier.">
            <MicrosoftSignIn
              tenant={tenant}
              clientId={clientId}
              tokenName={tokenName}
              disabled={!clientReady || !validTokenName || busy}
              onSignedIn={() => setSignedInAs(tokenName)}
            />
          </Field>
        ) : (
          <Field id="source-token" label="Token" hint="Enregistré dans le coffre système, jamais réaffiché.">
            <input {...technicalInput} id="source-token" type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} className={inputClass} />
          </Field>
        )}
        </>)}

        <div className="sm:col-span-2 flex flex-col gap-gutter-xs pt-gutter-xs border-t border-light-outline-variant/60">
          <span className="font-label text-label-md text-light-on-surface">Couleur d’identification</span>
          <span className="font-body text-body-sm text-light-on-surface-variant">
            Permet de repérer visuellement les tickets de cette source dans la liste et les filtres.
          </span>
          <SourceColorPicker
            idPrefix="add-source-color"
            value={color}
            onChange={(next) => {
              setColor(next);
              changed();
            }}
            previewLabel={id.trim() || 'ma-source'}
            previewKind={kind}
            disabled={busy}
          />
        </div>
      </div>

      {status.type === 'checked' && (
        <div role="status" className="px-gutter-md py-gutter-sm rounded flex items-center gap-gutter-sm bg-status-success-bg text-status-success-fg font-body text-body-sm">
          <Icon name="check_circle" size={16} />
          <span>
            Connecté en tant que <span className="font-mono text-mono-xs">{status.result.user.name || status.result.user.id}</span>
            {status.result.boards[0] && <> · {status.result.boards[0].name}</>} · {status.result.issues} ticket
            {status.result.issues > 1 ? 's' : ''} actif{status.result.issues > 1 ? 's' : ''}, dont {status.result.dispatchable} lançable
            {status.result.dispatchable > 1 ? 's' : ''} (assigné{status.result.dispatchable > 1 ? 's' : ''} à vous).
          </span>
        </div>
      )}
      {status.type === 'error' && (
        <div role="status" className="px-gutter-md py-gutter-sm rounded flex items-center gap-gutter-sm bg-status-error-bg text-status-error-fg font-body text-body-sm break-words">
          <Icon name="error" size={16} />
          <span className="min-w-0">{status.message}</span>
        </div>
      )}

      {(checkMissing.length > 0 || saveMissing.length > 0) && (
        <p role="note" aria-label="Informations manquantes" className="font-body text-body-sm text-light-on-surface-variant">
          {checkMissing.length > 0
            ? `Pour vérifier la connexion, renseignez : ${checkMissing.join(' ; ')}.`
            : `Pour ajouter la source, renseignez : ${saveMissing.join(' ; ')}.`}
        </p>
      )}

      <div className="flex flex-wrap items-center justify-end gap-gutter-sm">
        <button
          type="button"
          disabled={!canCheck || busy}
          onClick={check}
          className="inline-flex items-center justify-center px-gutter-md py-gutter-sm rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-lg whitespace-nowrap hover:bg-light-surface-container-low transition-colors duration-100 disabled:opacity-60"
        >
          {status.type === 'busy' && status.action === 'check' ? 'Vérification...' : 'Vérifier la connexion'}
        </button>
        <button
          type="submit"
          disabled={!ready || busy}
          className="inline-flex items-center justify-center px-gutter-lg py-gutter-sm rounded bg-light-primary text-light-on-primary font-label text-label-lg whitespace-nowrap hover:bg-light-primary-container transition-colors duration-100 disabled:opacity-45"
        >
          {status.type === 'busy' && status.action === 'save' ? 'Ajout...' : 'Ajouter la source'}
        </button>
      </div>
    </form>
  );
}
