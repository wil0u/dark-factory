import type { Run } from '../../types/factory';

const labels: Record<string, string> = {
  pending: 'En attente', running: 'En cours', skipped: 'Ignorée', completed: 'Terminée',
  interrupted: 'Interrompue', blocked: 'Bloquée', failed: 'Échec',
};

export function WorkflowSteps({ run }: { run: Run }) {
  const steps = run.steps || [];
  const done = steps.filter(s => ['completed', 'skipped'].includes(s.status)).length;
  return (
    <section aria-label="Étapes du workflow" className="flex flex-col gap-gutter-sm pt-gutter-md">
      <h3 className="font-title text-title-sm">{run.workflow_id} · {done}/{steps.length} étapes</h3>
      {steps.map(step => (
        <details key={step.step_id} className="rounded border border-light-outline-variant p-gutter-sm font-body text-body-sm">
          <summary className="cursor-pointer">
            <strong>{step.step_id}</strong> · {step.profile_id || step.type} · {labels[step.status] || step.status}
            {step.duration != null && ` · ${step.duration.toFixed(2)} s`}
            {step.tokens && ` · ${step.tokens.total_tokens} tokens`}
          </summary>
          {step.error && <p className="text-status-error-fg">{step.error}</p>}
          {Object.entries({
            Modèle: step.model, 'Session ACP': step.session_id, Entrées: step.inputs,
            Prompt: step.prompt, Résultat: step.result, 'Sortie brute': step.raw_output, Journal: step.logs,
          }).map(([label, value]) => value != null && (
            <div key={label} className="mt-gutter-sm">
              <h4 className="font-label">{label}</h4>
              <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all bg-light-surface-container-low p-gutter-sm font-mono text-mono-xs">
                {typeof value === 'string' ? value : JSON.stringify(value, null, 2)}
              </pre>
            </div>
          ))}
        </details>
      ))}
    </section>
  );
}
