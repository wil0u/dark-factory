import { technicalInput } from '../../components/AddSourceForm';
import { Section } from './shared';

interface AdvancedSectionProps {
  draft: string;
  disabled: boolean;
  onDraftChange: (value: string) => void;
}

/** The whole configuration as JSON; secrets only appear as references. Saved from the page's save bar. */
export function AdvancedSection({ draft, disabled, onDraftChange }: AdvancedSectionProps) {
  const lineCount = Math.max(12, draft.split('\n').length);
  return (
    <Section
      id="sec-advanced"
      title="Configuration avancée"
      description="Toute la configuration en JSON, pour les réglages sans formulaire. Les secrets n'y figurent que par référence."
    >
      <p className="text-body-sm text-light-on-surface-variant">
        Pour chaque source, <code>source_config</code> indique le fichier Markdown du projet.
        Le champ <code>default_workflow</code> sélectionne un scénario par son <code>id</code> dans <code>workflows_yaml</code>.
        S’il est vide, la source utilise son profil d’agent.
      </p>
      <label htmlFor="json-config-editor" className="font-label text-label-md text-light-on-surface">
        Configuration de l&apos;application
      </label>
      <div className="rounded border border-light-outline-variant bg-light-surface-container-low overflow-hidden flex font-mono text-mono-xs">
        <div
          aria-hidden="true"
          className="select-none px-gutter-md py-gutter-md bg-light-surface-container text-light-on-surface-variant text-right tabular-nums border-r border-light-outline-variant leading-relaxed"
        >
          {Array.from({ length: lineCount }, (_, idx) => (
            <div key={idx}>{idx + 1}</div>
          ))}
        </div>
        <textarea
          id="json-config-editor"
          {...technicalInput}
          value={draft}
          onChange={(e) => onDraftChange(e.target.value)}
          disabled={disabled}
          spellCheck={false}
          rows={lineCount}
          className="p-gutter-md text-light-on-surface bg-transparent leading-relaxed flex-1 resize-y font-mono text-mono-xs focus:outline-none overflow-x-auto whitespace-pre"
        />
      </div>
    </Section>
  );
}
