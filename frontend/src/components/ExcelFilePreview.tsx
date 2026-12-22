import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { Icon } from './Icon';

export type Role = 'id' | 'title' | 'state' | 'description' | 'labels' | 'assignee';
export type Columns = Record<Role, string>;

export const ROLE_LABELS: Record<Role, string> = {
  id: 'ID',
  title: 'Titre',
  state: 'Statut',
  description: 'Description',
  labels: 'Tags',
  assignee: 'Responsable',
};
const ROLES = Object.keys(ROLE_LABELS) as Role[];

interface Addition {
  role: 'id' | 'state' | 'labels';
  name: string;
  value?: string;
}

interface Recommendation {
  code: string;
  message: string;
  add?: Addition;
  optional?: boolean;
}

export interface Preview {
  file: string;
  modified: string;
  tables: { name: string; sheet: string }[];
  sheets: string[];
  area: { kind: 'table' | 'sheet'; name: string };
  header_row: number;
  top_rows: string[][];
  header: string[];
  rows: string[][];
  total_rows: number;
  columns: Record<Role, string | null>;
  distinct: Record<string, string[]>;
  terminal_values: string[];
  recommendations: Recommendation[];
}

interface AgentAdvice {
  columns: Record<Role, string | null>;
  active_states: string[];
  terminal_states: string[];
  new_columns: { name: string; role: Addition['role'] | null; reason: string }[];
  notes: string;
}

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
const list = (value: string) =>
  value
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean);
const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();
const has = (values: string[], value: string) => values.some((item) => same(item, value));

/**
 * Opens the local Excel file once its path is typed: the area holding the tickets, its first rows,
 * a role per column, the status values to sort, and what is missing. Reads only, except
 * « Ajouter au fichier », which writes after an explicit confirmation.
 */
export function ExcelFilePreview({
  path,
  ready,
  table,
  onTable,
  headerRow,
  onHeaderRow,
  columns,
  onColumns,
  activeStates,
  terminalStates,
  onStates,
  agent,
  agentLabel,
}: {
  path: string;
  ready: boolean;
  table: string;
  onTable: (value: string) => void;
  /** Sheet row holding the column names; empty: the first one. */
  headerRow: string;
  onHeaderRow: (value: string) => void;
  columns: Columns;
  onColumns: (columns: Partial<Columns>) => void;
  activeStates: string;
  terminalStates: string;
  onStates: (active: string, terminal: string) => void;
  agent: string;
  agentLabel: string;
}) {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<Addition | null>(null);
  const [writing, setWriting] = useState(false);
  const [written, setWritten] = useState<string | null>(null);
  const [advice, setAdvice] = useState<AgentAdvice | null>(null);
  const [asking, setAsking] = useState(false);
  // Suggestions fill the columns once per file and area; the operator's later choices stay.
  const applied = useRef<string | null>(null);
  const latest = useRef({ columns, activeStates, terminalStates });
  latest.current = { columns, activeStates, terminalStates };

  const adopt = (data: Preview, force = false) => {
    setPreview(data);
    const key = `${path}|${data.area.kind}:${data.area.name}|${data.header_row}`;
    if (!force && applied.current === key) return;
    applied.current = key;
    const current = latest.current;
    const changes: Partial<Columns> = {};
    for (const role of ROLES) {
      // A column absent from this file is replaced by the suggestion, or emptied.
      if (!has(data.header, current.columns[role])) changes[role] = data.columns[role] ?? '';
    }
    onColumns(changes);
    const stateColumn = changes.state ?? current.columns.state;
    const values = data.distinct[stateColumn] ?? [];
    if (values.length && !list(current.activeStates).length && !list(current.terminalStates).length) {
      onStates(
        values.filter((v) => !has(data.terminal_values, v)).join(', '),
        values.filter((v) => has(data.terminal_values, v)).join(', ')
      );
    }
  };

  const request = () => ({ path: path.trim(), table: table.trim(), ...(headerRow ? { header_row: Number(headerRow) } : {}) });

  useEffect(() => {
    setError(null);
    setAdvice(null);
    setWritten(null);
    if (!ready) {
      setPreview(null);
      return;
    }
    let current = true;
    const timer = window.setTimeout(async () => {
      setLoading(true);
      try {
        const data = await api<Preview>('/sources/excel/preview', 'POST', request());
        if (current) adopt(data);
      } catch (e) {
        if (current) {
          setPreview(null);
          setError(message(e));
        }
      } finally {
        if (current) setLoading(false);
      }
    }, 400);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, table, headerRow, ready]);

  const roleOf = (name: string) => ROLES.find((role) => columns[role] && same(columns[role], name)) ?? '';
  const chooseRole = (name: string, role: Role | '') => {
    const changes: Partial<Columns> = {};
    const previous = roleOf(name);
    if (previous) changes[previous] = '';
    if (role) changes[role] = name;
    onColumns(changes);
    if (role === 'state' && preview) {
      const values = preview.distinct[name] ?? [];
      onStates(
        values.filter((v) => !has(preview.terminal_values, v)).join(', '),
        values.filter((v) => has(preview.terminal_values, v)).join(', ')
      );
    }
  };

  // A status value cycles through: ignored → active → terminal → ignored.
  const cycleState = (value: string) => {
    const active = list(activeStates).filter((v) => !same(v, value));
    const terminal = list(terminalStates).filter((v) => !same(v, value));
    if (has(list(activeStates), value)) terminal.push(value);
    else if (!has(list(terminalStates), value)) active.push(value);
    onStates(active.join(', '), terminal.join(', '));
  };

  const addColumn = async (addition: Addition) => {
    setWriting(true);
    setError(null);
    try {
      const result = await api<{ added: string[]; rows: number; backup: string; preview: Preview }>(
        '/sources/excel/columns',
        'POST',
        { ...request(), add: [addition] }
      );
      setConfirming(null);
      setPreview(result.preview);
      onColumns({ [addition.role]: result.added[0] });
      if (addition.role === 'state' && addition.value && !list(activeStates).length) onStates(addition.value, terminalStates);
      setWritten(`Colonne « ${result.added[0]} » ajoutée sur ${result.rows} ligne(s). Copie de sauvegarde : ${result.backup}`);
    } catch (e) {
      setError(message(e));
    } finally {
      setWriting(false);
    }
  };

  const askAgent = async () => {
    setAsking(true);
    setError(null);
    try {
      setAdvice(await api<AgentAdvice>('/sources/excel/agent', 'POST', { ...request(), agent }));
    } catch (e) {
      setError(message(e));
    } finally {
      setAsking(false);
    }
  };

  const applyAdvice = (value: AgentAdvice) => {
    const changes: Partial<Columns> = {};
    for (const role of ROLES) if (value.columns[role]) changes[role] = value.columns[role] as string;
    onColumns(changes);
    if (value.active_states.length || value.terminal_states.length)
      onStates(value.active_states.join(', '), value.terminal_states.join(', '));
  };

  if (!ready) return null;
  const stateValues = preview ? (preview.distinct[columns.state] ?? []) : [];
  const areaValue = table.trim();
  const button =
    'inline-flex items-center justify-center gap-gutter-xs px-gutter-md py-gutter-xs rounded border border-light-outline-variant bg-light-surface-container-lowest font-label text-label-md text-light-on-surface hover:bg-light-surface-container-low disabled:opacity-60';

  return (
    <section aria-label="Aperçu du fichier Excel" className="sm:col-span-2 flex flex-col gap-gutter-sm rounded border border-light-outline-variant bg-light-surface-container-lowest p-gutter-md">
      <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
        <span className="font-label text-label-md text-light-on-surface">
          {preview
            ? `Aperçu de ${preview.file} · ${preview.total_rows} ligne${preview.total_rows > 1 ? 's' : ''} · modifié le ${new Date(preview.modified).toLocaleString('fr-FR')}`
            : loading
              ? 'Ouverture du fichier…'
              : 'Aperçu du fichier'}
        </span>
        {preview && (preview.tables.length > 0 || preview.sheets.length > 1) && (
          <label className="flex items-center gap-gutter-xs font-body text-body-sm text-light-on-surface-variant">
            Zone
            <select
              aria-label="Zone du fichier"
              value={areaValue}
              onChange={(e) => onTable(e.target.value)}
              className="rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-sm py-gutter-xs font-mono text-mono-sm"
            >
              <option value="">Automatique ({preview.area.kind === 'table' ? 'tableau' : 'feuille'} {preview.area.name})</option>
              {preview.tables.map((t) => (
                <option key={`t-${t.name}`} value={t.name}>
                  Tableau {t.name} (feuille {t.sheet})
                </option>
              ))}
              {preview.sheets.map((s) => (
                <option key={`s-${s}`} value={s}>
                  Feuille {s}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {error && (
        <div role="alert" className="flex items-center gap-gutter-sm rounded bg-status-error-bg px-gutter-md py-gutter-sm font-body text-body-sm text-status-error-fg break-words">
          <Icon name="error" size={16} />
          <span className="min-w-0">{error}</span>
        </div>
      )}
      {preview && preview.top_rows.length > 1 && (
        <label className="flex flex-wrap items-center gap-gutter-xs font-body text-body-sm text-light-on-surface-variant">
          Ligne des en-têtes
          <select
            aria-label="Ligne des en-têtes"
            value={String(preview.header_row)}
            onChange={(e) => onHeaderRow(e.target.value)}
            className="min-w-0 max-w-full rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-sm py-gutter-xs font-mono text-mono-sm"
          >
            {preview.top_rows.map((cells, position) => (
              <option key={position} value={position + 1}>
                Ligne {position + 1} : {cells.filter(Boolean).join(' · ').slice(0, 90) || '(vide)'}
              </option>
            ))}
            {preview.header_row > preview.top_rows.length && <option value={preview.header_row}>Ligne {preview.header_row}</option>}
          </select>
          <span>Celle qui contient les noms des colonnes.</span>
        </label>
      )}
      {written && (
        <div role="status" className="rounded bg-status-success-bg px-gutter-md py-gutter-sm font-body text-body-sm text-status-success-fg break-words">
          ✓ {written}
        </div>
      )}

      {preview && preview.header.length > 0 && (
        <>
          <span className="font-body text-body-sm text-light-on-surface-variant">
            Choisissez le rôle de chaque colonne. ID, Titre et Statut sont obligatoires.
          </span>
          <div className="overflow-x-auto">
            <table className="min-w-full border-collapse font-body text-body-sm">
              <thead>
                <tr>
                  {preview.header.map((name, position) => (
                    <th key={position} className="border border-light-outline-variant p-gutter-xs text-left align-top">
                      <div className="flex flex-col gap-gutter-xs">
                        <span className="font-label text-label-md text-light-on-surface">{name || '(sans nom)'}</span>
                        {name && (
                          <select
                            aria-label={`Rôle de la colonne ${name}`}
                            value={roleOf(name)}
                            onChange={(e) => chooseRole(name, e.target.value as Role | '')}
                            className="rounded border border-light-outline-variant bg-light-surface-container-lowest px-gutter-xs py-0.5 text-body-sm"
                          >
                            <option value="">—</option>
                            {ROLES.map((role) => (
                              <option key={role} value={role}>
                                {ROLE_LABELS[role]}
                              </option>
                            ))}
                          </select>
                        )}
                      </div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {preview.rows.map((row, r) => (
                  <tr key={r}>
                    {preview.header.map((_, c) => (
                      <td key={c} className="max-w-[16rem] truncate border border-light-outline-variant p-gutter-xs text-light-on-surface-variant" title={row[c] ?? ''}>
                        {row[c] ?? ''}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {stateValues.length > 0 && (
        <div className="flex flex-col gap-gutter-xs">
          <span className="font-body text-body-sm text-light-on-surface-variant">
            Valeurs de « {columns.state} » : cliquez pour passer d'ignorée à active, puis à terminale.
          </span>
          <div className="flex flex-wrap gap-gutter-xs" role="group" aria-label="Valeurs de statut">
            {stateValues.map((value) => {
              const kind = has(list(activeStates), value) ? 'active' : has(list(terminalStates), value) ? 'terminal' : 'ignored';
              return (
                <button
                  key={value}
                  type="button"
                  onClick={() => cycleState(value)}
                  aria-label={`${value} : ${kind === 'active' ? 'active' : kind === 'terminal' ? 'terminale' : 'ignorée'}`}
                  className={`rounded-full border px-gutter-sm py-0.5 font-body text-body-sm ${
                    kind === 'active'
                      ? 'border-light-primary bg-light-primary text-light-on-primary'
                      : kind === 'terminal'
                        ? 'border-light-outline-variant bg-light-surface-container-high text-light-on-surface line-through'
                        : 'border-dashed border-light-outline-variant text-light-on-surface-variant'
                  }`}
                >
                  {value}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {preview && preview.recommendations.length > 0 && (
        <ul aria-label="Recommandations" className="flex flex-col gap-gutter-xs">
          {preview.recommendations.map((item) => (
            <li key={item.code} className="flex flex-wrap items-center gap-gutter-sm font-body text-body-sm text-light-on-surface">
              <Icon name={item.optional ? 'info' : 'warning'} size={16} />
              <span className="min-w-0 flex-1">{item.message}</span>
              {item.add && (
                <button type="button" className={button} disabled={writing} onClick={() => setConfirming(item.add!)}>
                  Ajouter au fichier
                </button>
              )}
            </li>
          ))}
        </ul>
      )}

      {confirming && (
        <div role="alertdialog" aria-label="Confirmer l'ajout de colonne" className="flex flex-col gap-gutter-sm rounded border border-status-warning-fg/40 bg-status-warning-bg p-gutter-md font-body text-body-sm text-light-on-surface">
          <span>
            Dark Factory va ajouter la colonne <strong>« {confirming.name} »</strong> à droite des données de {preview?.file}
            {confirming.role === 'id' ? ', numérotée à partir de 1' : confirming.value ? `, à « ${confirming.value} »` : ''} pour les lignes
            existantes. OneDrive enverra la modification à SharePoint.
          </span>
          <span className="text-light-on-surface-variant">
            Fermez d'abord le fichier dans Excel. Une copie est gardée avant l'écriture. Les graphiques et images du classeur peuvent ne pas
            être conservés.
          </span>
          <div className="flex gap-gutter-sm">
            <button type="button" className={button} disabled={writing} onClick={() => addColumn(confirming)}>
              {writing ? 'Écriture…' : "Confirmer l'ajout"}
            </button>
            <button type="button" className={button} disabled={writing} onClick={() => setConfirming(null)}>
              Annuler
            </button>
          </div>
        </div>
      )}

      {preview && preview.header.length > 0 && (
        <div className="flex flex-col gap-gutter-xs border-t border-light-outline-variant/60 pt-gutter-sm">
          <div className="flex flex-wrap items-center gap-gutter-sm">
            <button type="button" className={button} disabled={asking} onClick={askAgent}>
              <Icon name="search" size={16} />
              {asking ? "L'agent analyse le fichier…" : "Demander à l'agent"}
            </button>
            <span className="font-body text-body-sm text-light-on-surface-variant">
              Envoie l'en-tête et 10 lignes à {agentLabel}, sans lui donner d'outil. Compter jusqu'à une minute.
            </span>
          </div>
          {advice && (
            <div aria-label="Suggestions de l'agent" className="flex flex-col gap-gutter-xs rounded bg-light-surface-container-low p-gutter-sm font-body text-body-sm text-light-on-surface">
              {advice.notes && <p className="whitespace-pre-wrap">{advice.notes}</p>}
              <p>
                Colonnes :{' '}
                {ROLES.filter((role) => advice.columns[role])
                  .map((role) => `${ROLE_LABELS[role]} → ${advice.columns[role]}`)
                  .join(', ') || 'aucune reconnue'}
                {advice.active_states.length > 0 && <> · actifs : {advice.active_states.join(', ')}</>}
                {advice.terminal_states.length > 0 && <> · terminaux : {advice.terminal_states.join(', ')}</>}
              </p>
              {advice.new_columns.map((column) => (
                <div key={column.name} className="flex flex-wrap items-center gap-gutter-sm">
                  <span className="min-w-0 flex-1">
                    Nouvelle colonne « {column.name} »{column.reason && <> : {column.reason}</>}
                  </span>
                  {column.role && !has(preview.header, column.name) && (
                    <button
                      type="button"
                      className={button}
                      disabled={writing}
                      onClick={() =>
                        setConfirming({ role: column.role!, name: column.name, ...(column.role === 'state' ? { value: 'À faire' } : {}) })
                      }
                    >
                      Ajouter au fichier
                    </button>
                  )}
                </div>
              ))}
              <div>
                <button type="button" className={button} onClick={() => applyAdvice(advice)}>
                  Appliquer les suggestions
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
