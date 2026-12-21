import type { FactoryState, Ticket } from '../types/factory';
import { buildSourcesById, resolveSourceColor } from './sourceColors';

export const KIND_LABELS: Record<string, string> = {
  github: 'GitHub',
  gitlab: 'GitLab',
  azure_devops: 'Azure DevOps',
  m365_excel: 'Excel',
  m365_list: 'SharePoint',
  demo: 'Démo',
};

export function ticketSourceIds(ticket: Ticket): string[] {
  return ticket.source_ids?.length ? ticket.source_ids : [ticket.source_id];
}

/** Match board(s) and checkout on the same route, even when two boards report one ticket. */
export function ticketSources(tickets: Ticket[], sources: FactoryState['sources'] = []) {
  const byId = buildSourcesById(sources);
  const ids = new Set([...byId.keys(), ...tickets.flatMap(ticketSourceIds)]);
  const repositories = new Set(
    sources.map((source) => source.repository).filter((path): path is string => !!path)
  );
  const basename = (path: string) => path.split(/[\\/]/).filter(Boolean).pop() || path;
  const names = new Map<string, number>();
  for (const path of repositories) names.set(basename(path), (names.get(basename(path)) ?? 0) + 1);
  const repoLabel = (path: string) => (names.get(basename(path)) === 1 ? basename(path) : path);
  const sourceLabel = (id: string) => {
    const kind = byId.get(id)?.kind;
    return `${kind ? KIND_LABELS[kind] || kind : 'Source inconnue'} · ${id}`;
  };
  const describeSource = (id: string) => {
    const path = byId.get(id)?.repository;
    return path ? `${sourceLabel(id)} · ${repoLabel(path)}` : sourceLabel(id);
  };
  return {
    byId,
    boards: [...ids].sort().map((id) => ({
      id,
      label: sourceLabel(id),
      kind: byId.get(id)?.kind ?? null,
      color: resolveSourceColor(id, byId),
    })),
    repositories: [...repositories].sort().map((path) => ({ path, label: repoLabel(path) })),
    matches(ticket: Ticket, selectedSources: string[] | string, repository: string) {
      const list = Array.isArray(selectedSources)
        ? selectedSources
        : selectedSources
          ? [selectedSources]
          : [];
      const wanted = list.length ? new Set(list) : null;
      return ticketSourceIds(ticket).some(
        (id) => (!wanted || wanted.has(id)) && (!repository || byId.get(id)?.repository === repository)
      );
    },
    describeSource,
    describe(ticket: Ticket) {
      return ticketSourceIds(ticket).map(describeSource).join(' / ');
    },
  };
}
