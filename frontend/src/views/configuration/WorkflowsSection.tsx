import { useDeferredValue, useMemo, useRef } from 'react';
import { isMap, isScalar, isSeq, parseAllDocuments } from 'yaml';
import type { Settings, Ticket } from '../../types/factory';
import { developmentWorkflow, WorkflowHelp } from './PromptHelp';
import { PromptPreview } from './PromptPreview';
import { Section, secondaryButton } from './shared';

const scalar = (value: unknown) => typeof value === 'string' ? value : '';
const kinds: Record<string, string> = { acp: 'Agent', approval: 'Validation', command: 'Commande', python: 'Python' };

// Read positions from the YAML syntax tree so navigation never rewrites the user's text.
function outline(text: string) {
  return parseAllDocuments(text).map(doc => {
    const error = doc.errors[0];
    const id = scalar(doc.get('id'));
    const steps = doc.get('steps');
    return {
      id,
      error: error?.message,
      steps: isMap(steps) ? steps.items.map(({ key, value }) => {
        const get = (field: string) => isMap(value) ? value.get(field) : undefined;
        const deps = get('depends_on');
        const type = scalar(get('type'));
        return {
          name: isScalar(key) ? scalar(key.value) : '',
          range: isScalar(key) ? key.range : null,
          kind: Object.hasOwn(kinds, type) ? kinds[type] : type,
          detail: scalar(get('profile')) || scalar(get('function')) || scalar(get('title')),
          after: isSeq(deps) ? deps.items.map(item => isScalar(item) && scalar(item.value)).filter(Boolean).join(', ') : '',
          when: scalar(get('when')),
        };
      }) : [],
    };
  });
}

interface Props {
  draft: Settings | null;
  saving: boolean;
  tickets: Ticket[];
  onChange: (text: string) => void;
}

export default function WorkflowsSection({ draft, saving, tickets, onChange }: Props) {
  const editor = useRef<HTMLTextAreaElement>(null);
  const text = draft?.workflows_yaml || '';
  const deferred = useDeferredValue(text);
  const flows = useMemo(() => outline(deferred), [deferred]);
  const profile = draft?.profiles[0]?.id;
  const example = developmentWorkflow(profile || 'dcode');
  const disabled = !draft || saving;
  function insertExample() {
    let name = 'livraison';
    for (let i = 2; flows.some(flow => flow.id === name); i++) name = 'livraison-' + i;
    const prefix = text && !text.endsWith('\n') ? text + '\n' : text;
    onChange(prefix + (flows.length ? '---\n' : '') + example.replace('id: livraison', 'id: ' + name));
  }

  return (
    <Section id="workflow-heading" title="Workflows"
      description="Composez vos étapes en YAML, puis choisissez le workflow dans Sources ou sur un ticket."
      aside={<button type="button" className={secondaryButton} disabled={disabled || text !== deferred}
        onClick={insertExample}>+ Ajouter un exemple</button>}>
      <div className="grid gap-gutter-lg lg:grid-cols-[minmax(16rem,2fr)_minmax(0,3fr)]">
        <aside className="min-w-0 flex flex-col gap-gutter-sm">
          <h3 className="font-title text-title-sm">Aperçu des étapes</h3>
          <div className="space-y-3 max-h-[60vh] overflow-auto">
            {!flows.length && <div className="rounded-md border border-dashed border-light-outline-variant p-gutter-lg text-body-sm">
              <strong>Créez votre premier workflow</strong>
              <p className="mt-gutter-sm">Collez du YAML ou ajoutez l’exemple de livraison pour parcourir le plan, l’implémentation, les tests et la revue.</p>
            </div>}
            {flows.map((flow, index) => {
              const sources = draft?.sources.filter(s => s.default_workflow === flow.id).map(s => s.id);
              return <article key={index} className="rounded-md border border-light-outline-variant overflow-hidden break-words">
                <header className="bg-light-surface-container-low p-gutter-md">
                  <h4 className="font-title text-title-sm">{flow.id || 'Workflow ' + (index + 1)}</h4>
                  {!!sources?.length && <p className="text-body-sm">Par défaut pour {sources.join(', ')}</p>}
                </header>
                {flow.error ? <pre role="status" className="p-gutter-md whitespace-pre-wrap text-mono-xs bg-status-error-bg text-status-error-fg">{flow.error}</pre>
                  : !flow.steps.length ? <p className="p-gutter-md text-body-sm">Ajoutez des étapes sous <code>steps</code>.</p>
                  : <ul className="divide-y divide-light-outline-variant">
                    {flow.steps.map((step, i) => <li key={i}>
                      <button type="button" className="w-full text-left p-gutter-md hover:bg-light-surface-container-low"
                        disabled={disabled || !step.range || text !== deferred}
                        title="Afficher dans le YAML"
                        onClick={() => {
                          const field = editor.current;
                          if (!field || !step.range) return;
                          field.focus();
                          field.setSelectionRange(step.range[0], step.range[1]);
                          const line = text.slice(0, step.range[0]).split('\n').length;
                          field.scrollTop = Math.max(0, line - 4) * parseFloat(getComputedStyle(field).lineHeight);
                        }}>
                        <span className="flex flex-wrap items-center justify-between gap-gutter-xs">
                          <strong className="font-mono text-mono-sm">{step.name}</strong>
                          <span className="rounded bg-light-secondary-container px-gutter-sm py-0.5 text-label-sm">{step.kind} {step.detail}</span>
                        </span>
                        <span className="block mt-gutter-xs text-body-sm text-light-on-surface-variant">
                          {step.after ? 'Après ' + step.after : 'Au démarrage'}{step.when && ' · Si ' + step.when}
                        </span>
                      </button>
                    </li>)}
                  </ul>}
              </article>;
            })}
          </div>
        </aside>
        <div className="min-w-0 flex flex-col gap-gutter-sm">
          <label htmlFor="workflow-yaml" className="font-title text-title-sm">Workflows YAML</label>
          <textarea ref={editor} id="workflow-yaml" rows={20} wrap="off" spellCheck={false} disabled={disabled}
            className="w-full rounded-md border border-light-outline-variant bg-light-surface-container-low p-gutter-md font-mono text-mono-sm leading-6 focus:outline-light-primary"
            placeholder={example} value={text} onChange={e => onChange(e.target.value)} />
          <p className="text-body-sm text-light-on-surface-variant">Séparez les workflows par une ligne <code>---</code>. Cliquez sur une étape pour la retrouver dans le YAML.</p>
        </div>
      </div>
      {draft?.execution_mode !== 'podman' && <p className="border-l-2 border-light-primary pl-gutter-md text-body-sm">
        En mode local, les commandes s’exécutent sur votre machine, y compris lors d’un lancement par tag.
      </p>}
      <WorkflowHelp profile={profile} />
      {draft && <PromptPreview draft={draft} tickets={tickets} sourceIds={draft.sources.map(s => s.id)} />}
    </Section>
  );
}
