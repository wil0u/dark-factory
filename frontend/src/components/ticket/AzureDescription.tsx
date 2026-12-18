import { parseFragment, type DefaultTreeAdapterTypes } from 'parse5';
import { createElement, useMemo, type ReactNode } from 'react';
import { safeUrl } from '../../api';

// Parse Azure's System.Description as data. Never copy a node or its attributes into the DOM.
const allowed = new Set([
  'p', 'div', 'br', 'strong', 'b', 'em', 'i', 'u', 's', 'code', 'pre', 'blockquote',
  'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'table', 'thead', 'tbody', 'tfoot', 'tr', 'th', 'td',
]);
const discard = new Set(['script', 'style', 'iframe', 'object', 'template', 'svg', 'math', 'noscript']);

function renderNodes(nodes: DefaultTreeAdapterTypes.ChildNode[], depth = 0): ReactNode {
  if (depth > 64) return null;
  return nodes.map((node, key) => {
    if ('value' in node) return node.value;
    if (!('tagName' in node) || discard.has(node.tagName)) return null;
    const children = renderNodes(node.childNodes, depth + 1);
    if (node.tagName === 'a') {
      const href = safeUrl(node.attrs.find((attr) => attr.name === 'href')?.value);
      return href ? <a key={key} href={href} target="_blank" rel="noopener noreferrer">{children}</a> : children;
    }
    if (!allowed.has(node.tagName)) return children;
    if (node.tagName === 'br') return <br key={key} />;
    return createElement(node.tagName, { key }, children);
  });
}

export default function AzureDescription({ text }: { text: string }) {
  const content = useMemo(() => renderNodes(parseFragment(text).childNodes), [text]);
  return <div className="azure-description">{content}</div>;
}
