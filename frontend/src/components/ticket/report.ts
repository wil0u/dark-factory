import type { DefaultTreeAdapterTypes } from 'parse5';

type Files = Record<string, string>;
const tags = new Set('a article aside main header footer section nav div span p pre code blockquote figure figcaption h1 h2 h3 h4 h5 h6 ul ol li dl dt dd details summary table thead tbody tr th td b strong em i u s small mark br hr img'.split(' '));
const escape = (text: string) => text.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('"', '&quot;');
export const decode = (data: string) => new TextDecoder().decode(Uint8Array.from(atob(data), c => c.charCodeAt(0)));
export function image(files: Files, path: string) {
  if (!Object.hasOwn(files, path) || !/\.(png|jpe?g)$/i.test(path)) return '';
  return 'data:image/' + (/\.png$/i.test(path) ? 'png' : 'jpeg') + ';base64,' + files[path];
}

// All navigation stays within one opaque, scriptless document. Never emit a source URL.
export async function report(files: Files, entry: string) {
  const { parseFragment } = await import('parse5');
  const pages = [entry, ...Object.keys(files).filter(k => k !== entry && /\.html?$/i.test(k))];
  const anchors = new Map<string, string>();
  function anchor(page: string, hash = '') {
    if (!hash) return 'page' + pages.indexOf(page);
    const key = page + '#' + hash;
    if (!anchors.has(key)) anchors.set(key, 'target' + anchors.size);
    return anchors.get(key);
  }
  function resolve(page: string, ref: string) {
    if (/[:%?\\]|^\//.test(ref)) return '';
    const parts = page.split('/').slice(0, -1);
    for (const part of ref.split('/')) {
      if (part === '..') { if (!parts.pop()) return ''; }
      else if (part && part !== '.') parts.push(part);
    }
    const key = parts.join('/');
    return Object.hasOwn(files, key) ? key : '';
  }
  let budget = 32 * 1024 * 1024;
  function resource(data: string) {
    budget -= data.length;
    if (budget < 0) throw new Error('Rapport trop volumineux');
    return data;
  }
  function css(page: string, text: string) {
    return text.replace(/url\(\s*['"]?([^'")]+)['"]?\s*\)/gi, (_, ref) =>
      'url("' + resource(image(files, resolve(page, ref))) + '")').replaceAll('<', '');
  }
  function render(page: string, nodes: DefaultTreeAdapterTypes.ChildNode[], depth = 0): string {
    if (depth > 64) return '';
    return nodes.map(node => {
      if ('value' in node) return escape(node.value);
      if (!('tagName' in node)) return '';
      const tag = node.tagName;
      const attr = (name: string) => node.attrs.find(a => a.name === name)?.value ?? '';
      if (tag === 'link' && attr('rel') === 'stylesheet') {
        const path = resolve(page, attr('href'));
        return /\.css$/i.test(path) ? '<style>' + css(path, decode(resource(files[path]))) + '</style>' : '';
      }
      if (tag === 'style') return '<style>' + css(page, node.childNodes.map(n => 'value' in n ? n.value : '').join('')) + '</style>';
      if (!tags.has(tag)) return '';
      let attrs = '';
      for (const key of ['class', 'alt', 'title', 'colspan', 'rowspan', 'width', 'height', 'style']) {
        if (attr(key)) attrs += ' ' + key + '="' + escape(attr(key)) + '"';
      }
      if (attr('id')) attrs += ' id="' + anchor(page, attr('id')) + '"';
      if (tag === 'a') {
        const [ref, hash] = attr('href').split('#');
        const target = ref ? resolve(page, ref) : page;
        if (pages.includes(target)) attrs += ' href="#' + anchor(target, hash) + '"';
      }
      if (tag === 'img') attrs += ' src="' + resource(image(files, resolve(page, attr('src')))) + '"';
      return '<' + tag + attrs + '>' + render(page, node.childNodes, depth + 1) + '</' + tag + '>';
    }).join('');
  }
  return `<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
    <style>body{font-family:system-ui} img{max-width:100%}
    body>article{display:none!important}
    body>article:target,body>article:has(:target),body:not(:has(:target))>article:first-of-type{display:block!important}</style>`
    + pages.map(page => '<article id="' + anchor(page) + '">' + render(page, parseFragment(decode(files[page])).childNodes) + '</article>').join('');
}
