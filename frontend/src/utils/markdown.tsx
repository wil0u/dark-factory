import type { ReactNode } from 'react';
import { safeUrl } from '../api';

/**
 * The Markdown agents write in plans: headings, lists (with task boxes), code blocks, quotes,
 * rules, emphasis, inline code and links. Rendered as React elements, never as HTML, so text from
 * an agent or a ticket cannot inject markup.
 */

type Block =
  | { type: 'heading'; level: number; text: string }
  | { type: 'code'; text: string }
  | { type: 'list'; ordered: boolean; items: { text: string; depth: number }[] }
  | { type: 'quote'; text: string }
  | { type: 'rule' }
  | { type: 'paragraph'; text: string };

const FENCE = /^\s*(```|~~~)/;
const HEADING = /^(#{1,6})\s+(.*?)\s*#*\s*$/;
const RULE = /^\s*([-*_])(\s*\1){2,}\s*$/;
const ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const QUOTE = /^\s*>\s?(.*)$/;

export function parseBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  const lines = text.replace(/\r\n?/g, '\n').split('\n');
  let paragraph: string[] = [];
  const flush = () => {
    if (paragraph.length) blocks.push({ type: 'paragraph', text: paragraph.join(' ') });
    paragraph = [];
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const fence = FENCE.exec(line);
    if (fence) {
      flush();
      const code: string[] = [];
      for (i++; i < lines.length && !lines[i].trim().startsWith(fence[1]); i++) code.push(lines[i]);
      blocks.push({ type: 'code', text: code.join('\n') });
      continue;
    }
    if (!line.trim()) {
      flush();
      continue;
    }
    const heading = HEADING.exec(line);
    if (heading) {
      flush();
      blocks.push({ type: 'heading', level: heading[1].length, text: heading[2] });
      continue;
    }
    if (RULE.test(line)) {
      flush();
      blocks.push({ type: 'rule' });
      continue;
    }
    const item = ITEM.exec(line);
    if (item) {
      flush();
      const ordered = /\d/.test(item[2]);
      const last = blocks[blocks.length - 1];
      const entry = { text: item[3], depth: Math.floor(item[1].replace(/\t/g, '  ').length / 2) };
      if (last?.type === 'list' && (last.ordered === ordered || entry.depth > 0)) last.items.push(entry);
      else blocks.push({ type: 'list', ordered, items: [entry] });
      continue;
    }
    const quote = QUOTE.exec(line);
    if (quote) {
      flush();
      const last = blocks[blocks.length - 1];
      if (last?.type === 'quote') last.text += ' ' + quote[1];
      else blocks.push({ type: 'quote', text: quote[1] });
      continue;
    }
    // An indented line right after a list item continues that item.
    const last = blocks[blocks.length - 1];
    if (!paragraph.length && /^\s+/.test(line) && last?.type === 'list') {
      last.items[last.items.length - 1].text += ' ' + line.trim();
      continue;
    }
    paragraph.push(line.trim());
  }
  flush();
  return blocks;
}

const INLINE = /(`[^`]+`)|(\*\*[^*]+\*\*|__[^_]+__)|(\*[^*\s][^*]*\*|\b_[^_\s][^_]*_\b)|(\[[^\]]+\]\([^)\s]+\))/;

export function inline(text: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  let rest = text;
  let key = 0;
  while (rest) {
    const match = INLINE.exec(rest);
    if (!match) {
      nodes.push(rest);
      break;
    }
    if (match.index) nodes.push(rest.slice(0, match.index));
    const [token, code, strong, em, link] = match;
    if (code) {
      nodes.push(
        <code key={key++} className="px-1 rounded-sm bg-light-surface-container font-mono text-mono-xs text-light-on-surface">
          {code.slice(1, -1)}
        </code>
      );
    } else if (strong) {
      nodes.push(<strong key={key++}>{inline(strong.slice(2, -2))}</strong>);
    } else if (em) {
      nodes.push(<em key={key++}>{inline(em.slice(1, -1))}</em>);
    } else if (link) {
      const [, label, url] = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(link)!;
      const href = safeUrl(url);
      nodes.push(
        href ? (
          <a key={key++} href={href} target="_blank" rel="noreferrer" className="text-light-primary underline">
            {inline(label)}
          </a>
        ) : (
          label
        )
      );
    }
    rest = rest.slice(match.index + token.length);
  }
  return nodes;
}

function itemContent(text: string): ReactNode {
  const task = /^\[([ xX])\]\s+(.*)$/.exec(text);
  if (!task) return inline(text);
  return (
    <>
      <span aria-hidden="true" className="font-mono">{task[1] === ' ' ? '☐ ' : '☑ '}</span>
      {inline(task[2])}
    </>
  );
}

const HEADING_CLASS = [
  'font-headline text-headline-md',
  'font-headline text-headline-sm',
  'font-title text-title-md',
  'font-title text-title-sm',
  'font-title text-title-sm',
  'font-title text-title-sm',
];

export function Markdown({ text }: { text: string }) {
  return (
    <div className="flex flex-col gap-gutter-md font-body text-body-md text-light-on-surface max-w-prose break-words">
      {parseBlocks(text).map((block, index) => {
        switch (block.type) {
          case 'heading': {
            const Tag = `h${Math.min(block.level + 2, 6)}` as 'h3';
            return (
              <Tag key={index} className={`${HEADING_CLASS[block.level - 1]} text-light-on-surface`}>
                {inline(block.text)}
              </Tag>
            );
          }
          case 'code':
            return (
              <pre key={index} className="px-gutter-md py-gutter-sm rounded bg-light-surface-container-low border border-light-outline-variant font-mono text-mono-xs overflow-x-auto whitespace-pre">
                {block.text}
              </pre>
            );
          case 'list': {
            const Tag = block.ordered ? 'ol' : 'ul';
            return (
              <Tag key={index} className={`flex flex-col gap-gutter-xs pl-gutter-lg ${block.ordered ? 'list-decimal' : 'list-disc'}`}>
                {block.items.map((item, i) => (
                  <li key={i} style={item.depth ? { marginLeft: `${item.depth * 1.25}rem` } : undefined}>
                    {itemContent(item.text)}
                  </li>
                ))}
              </Tag>
            );
          }
          case 'quote':
            return (
              <blockquote key={index} className="pl-gutter-md border-l-2 border-light-outline-variant text-light-on-surface-variant">
                {inline(block.text)}
              </blockquote>
            );
          case 'rule':
            return <hr key={index} className="border-light-outline-variant" />;
          default:
            return <p key={index}>{inline(block.text)}</p>;
        }
      })}
    </div>
  );
}
