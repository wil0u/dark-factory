import type { DiffLine } from '../types/factory';

/** Above this many line pairs, versions are shown as replaced rather than diffed line by line. */
const MAX_CELLS = 4_000_000;

/** Line diff between two versions of a plan (longest common subsequence). */
export function lineDiff(before: string, after: string): DiffLine[] {
  const a = before ? before.split('\n') : [];
  const b = after ? after.split('\n') : [];
  if ((a.length + 1) * (b.length + 1) > MAX_CELLS) {
    return [...a.map((content) => ({ type: 'del' as const, content: '-' + content })), ...b.map((content) => ({ type: 'add' as const, content: '+' + content }))];
  }
  const width = b.length + 1;
  // common[i * width + j]: longest common subsequence of a[i:] and b[j:].
  const common = new Uint32Array((a.length + 1) * width);
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      common[i * width + j] =
        a[i] === b[j] ? common[(i + 1) * width + j + 1] + 1 : Math.max(common[(i + 1) * width + j], common[i * width + j + 1]);
    }
  }
  const lines: DiffLine[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      lines.push({ type: 'context', content: ' ' + a[i] });
      i++;
      j++;
    } else if (i < a.length && (j === b.length || common[(i + 1) * width + j] >= common[i * width + j + 1])) {
      // Removed lines come before the lines that replace them.
      lines.push({ type: 'del', content: '-' + a[i++] });
    } else {
      lines.push({ type: 'add', content: '+' + b[j++] });
    }
  }
  return lines;
}
