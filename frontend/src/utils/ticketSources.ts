import type { FactoryState, Ticket } from '../types/factory';

export const KIND_LABELS: Record<string, string> = { github: 'GitHub', gitlab: 'GitLab', azure_devops: 'Azure DevOps', m365_excel: 'Excel', m365_list: 'SharePoint', demo: 'Démo' };

function sourceIds(ticket: Ticket) {
  return ticket.source_ids?.length ? ticket.source_ids : [ticket.source_id];
}

/** Match a board and its checkout on the same route, even when two boards report one ticket. */
export function ticketSources(tickets: Ticket[], sources: FactoryState['sources'] = []) {
  const byId = new Map(sources.map((source) => [source.id, source]));
  const ids = new Set([...byId.keys(), ...tickets.flatMap(sourceIds)]);
  const repositories = new Set(sources.map((source) => source.repository).filter((path): path is string => !!path));
  const basename = (path: string) => path.split(/[\\/]/).filter(Boolean).pop() || path;
  const names = new Map<string, number>();
  for (const path of repositories) names.set(basename(path), (names.get(basename(path)) ?? 0) + 1);
  const repoLabel = (path: string) => names.get(basename(path)) === 1 ? basename(path) : path;
  const sourceLabel = (id: string) => {
    const kind = byId.get(id)?.kind;
    return `${kind ? KIND_LABELS[kind] || kind : 'Source inconnue'} · ${id}`;
  };
  return {
    boards: [...ids].sort().map((id) => ({ id, label: sourceLabel(id) })),
    repositories: [...repositories].sort().map((path) => ({ path, label: repoLabel(path) })),
    matches(ticket: Ticket, board: string, repository: string) {
      return sourceIds(ticket).some((id) => (!board || id === board) && (!repository || byId.get(id)?.repository === repository));
    },
    describe(ticket: Ticket) {
      return sourceIds(ticket).map((id) => {
        const path = byId.get(id)?.repository;
        return path ? `${sourceLabel(id)} · ${repoLabel(path)}` : sourceLabel(id);
      }).join(' / ');
    },
  };
}
