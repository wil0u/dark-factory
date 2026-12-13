import { TicketItem, TicketStatus } from '../types/factory';

export function formatDuration(totalSeconds: number): string {
  const mins = Math.floor(Math.max(0, totalSeconds) / 60);
  const secs = Math.max(0, totalSeconds) % 60;
  return `${String(mins).padStart(2, '0')}m ${String(secs).padStart(2, '0')}s`;
}

export function formatTimeNow(): string {
  const now = new Date();
  return [
    String(now.getHours()).padStart(2, '0'),
    String(now.getMinutes()).padStart(2, '0'),
    String(now.getSeconds()).padStart(2, '0'),
  ].join(':');
}

export function getStatusBadgeStyle(status: TicketStatus): {
  bgClass: string;
  fgClass: string;
  dotClass?: string;
  pulse: boolean;
} {
  switch (status) {
    case 'En cours':
    case 'En file':
      return {
        bgClass: 'bg-status-info-bg',
        fgClass: 'text-status-info-fg',
        dotClass: 'bg-status-info-fg',
        pulse: true,
      };
    case 'À revoir':
      return {
        bgClass: 'bg-status-attention-bg',
        fgClass: 'text-status-attention-fg',
        pulse: false,
      };
    case 'Validé localement':
      return {
        bgClass: 'bg-status-success-bg',
        fgClass: 'text-status-success-fg',
        pulse: false,
      };
    case 'Échec':
    case 'Interrompu':
      return {
        bgClass: 'bg-status-error-bg',
        fgClass: 'text-status-error-fg',
        pulse: false,
      };
    case 'À réaccepter':
      return {
        bgClass: 'bg-status-reaccept-bg',
        fgClass: 'text-status-reaccept-fg',
        pulse: false,
      };
    case 'À examiner':
    case 'Ignoré':
    default:
      return {
        bgClass: 'bg-status-neutral-bg',
        fgClass: 'text-status-neutral-fg',
        pulse: false,
      };
  }
}

export function buildPatchContent(ticket: TicketItem): string {
  if (ticket.diffFiles.length === 0) {
    return `# Aucun diff disponible pour ${ticket.id} (${ticket.branch})\n`;
  }
  return ticket.diffFiles
    .map((file) => {
      const header = [
        `diff --git a/${file.path} b/${file.path}`,
        `--- a/${file.path}`,
        `+++ b/${file.path}`,
        file.hunkHeader,
      ].join('\n');
      const body = file.lines
        .map((line) => {
          if (line.type === 'context') return ` ${line.content.replace(/^\s{2}/, '')}`;
          return line.content.replace(/^([+-])\s/, '$1');
        })
        .join('\n');
      return `${header}\n${body}`;
    })
    .join('\n\n');
}

export function buildCommitsContent(ticket: TicketItem): string {
  const shortId = ticket.id.toLowerCase();
  const filesSummary =
    ticket.diffFiles.length > 0
      ? ticket.diffFiles.map((f) => ` ${f.path} | +${f.additions} -${f.deletions}`).join('\n')
      : ' (aucun fichier modifié)';
  return [
    `From 8f3a1c2d9e4b7012a56c3d8e9f0123456789abcd Mon Sep 17 00:00:00 2001`,
    `From: Dark Factory Agent <agent@dark-factory.local>`,
    `Date: ${new Date().toUTCString()}`,
    `Subject: [PATCH ${ticket.id}] ${ticket.title}`,
    ``,
    `Branche : ${ticket.branch}`,
    `Worktree : ${ticket.worktree}`,
    `Source : ${ticket.source}`,
    ``,
    ticket.report.summary,
    ``,
    `---`,
    filesSummary,
    ``,
    `Ref: ${shortId}`,
  ].join('\n');
}

export function downloadTextFile(filename: string, content: string): void {
  const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
