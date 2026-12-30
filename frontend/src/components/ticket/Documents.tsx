import { useEffect, useState } from 'react';
import { api } from '../../api';
import type { StepArtifact } from '../../types/factory';
import { Markdown } from '../../utils/markdown';
import { decode, image, report } from './report';

type Files = Record<string, string>;
function Reader({ path, entry }: { path: string; entry: string }) {
  const [files, setFiles] = useState<Files>();
  const [url, setUrl] = useState('');
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    let blob = '';
    api<{files: Files}>(path).then(async ({ files }) => {
      if (!active) return;
      if (/\.html?$/i.test(entry)) {
        const html = await report(files, entry);
        if (!active) return;
        blob = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
        setUrl(blob);
      }
      setFiles(files);
    }).catch(e => active && setError(e.message));
    return () => { active = false; if (blob) URL.revokeObjectURL(blob); };
  }, [path, entry]);
  if (error) return <p role="alert">{error}</p>;
  if (!files) return <p>Chargement…</p>;
  if (url) return <iframe title={entry} className="w-full min-h-96 flex-1 bg-white" sandbox="" referrerPolicy="no-referrer" src={url} />;
  const src = image(files, entry);
  if (src) return <img src={src} alt={entry} className="max-w-full" />;
  const text = decode(files[entry]);
  if (/\.(md|markdown)$/i.test(entry)) return <Markdown text={text} />;
  return <pre className="whitespace-pre-wrap break-words">{text}</pre>;
}

function Document({ item, runId }: { item: StepArtifact; runId: string }) {
  const [open, setOpen] = useState(false);
  const [large, setLarge] = useState(false);
  const path = '/runs/' + runId + '/documents/' + item.id;
  if (!item.id || !item.entrypoint) return <p className="text-status-attention-fg">{item.label} · {item.error}</p>;
  const preview = /\.(md|markdown|txt|log|json|png|jpe?g|html?)$/i.test(item.entrypoint);
  return (
    <div className={'flex flex-col gap-gutter-sm p-gutter-sm bg-light-surface-container-lowest ' +
      (large ? 'fixed inset-3 z-50 overflow-auto shadow-lg' : 'rounded border border-light-outline-variant')}>
      <div className="flex flex-wrap gap-gutter-md items-center text-body-sm">
        <strong className="mr-auto">{item.label}</strong>
        {preview && <button className="underline" onClick={() => { setOpen(!open); setLarge(false); }}>{open ? 'Retour' : 'Ouvrir'}</button>}
        {open && <button className="underline" onClick={() => setLarge(!large)}>{large ? 'Réduire' : 'Agrandir'}</button>}
        <a className="underline" href={'/api/v1' + path + '?download=true'} download>Télécharger</a>
      </div>
      {open && <Reader path={path} entry={item.entrypoint} />}
    </div>
  );
}

export function Documents({ runId, items }: { runId: string; items?: StepArtifact[] }) {
  return items?.map((item, index) => <Document key={item.id ?? index} item={item} runId={runId} />);
}
