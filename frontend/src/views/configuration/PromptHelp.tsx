import { useState, type ReactNode } from 'react';
import { secondaryButton } from './shared';

function Help({ title, children }: { title: string; children: ReactNode }) {
  return (
    <details className="rounded border border-light-outline-variant bg-light-surface-container-low px-gutter-md py-gutter-sm font-body text-body-sm">
      <summary className="cursor-pointer font-medium text-light-primary">{title}</summary>
      <div className="mt-gutter-sm flex flex-col gap-gutter-sm break-words">{children}</div>
    </details>
  );
}

function Example({ title, code }: { title: string; code: string }) {
  const [feedback, setFeedback] = useState('');
  async function copy() {
    try {
      await navigator.clipboard.writeText(code);
      setFeedback('Copié');
    } catch {
      setFeedback('Sélectionnez le texte pour le copier manuellement.');
    }
  }
  return (
    <div className="min-w-0 rounded bg-light-surface-container-lowest p-gutter-sm">
      <div className="flex flex-wrap items-center gap-gutter-sm">
        <strong className="mr-auto">{title}</strong>
        <span role="status">{feedback}</span>
        <button type="button" className={secondaryButton} onClick={copy} aria-label={`Copier – ${title}`}>Copier</button>
      </div>
      <pre className="mt-gutter-xs whitespace-pre-wrap font-mono text-mono-xs">{code}</pre>
    </div>
  );
}

function Variables({ ticket }: { ticket: 'issue' | 'ticket' }) {
  return (
    <div>
      <p><code>{`{{ ${ticket}.title }}`}</code> donne le titre du ticket. Remplacez <code>title</code> par <code>identifier</code> pour sa référence, <code>description</code> pour son contenu ou <code>state</code> pour son état.</p>
      <p><code>{`{{ ${ticket}.labels | json }}`}</code> affiche les étiquettes sous forme de liste JSON.</p>
      <p><code>{'{{ attempt }}'}</code> indique le numéro de reprise.</p>
      <details className="mt-gutter-xs">
        <summary className="cursor-pointer text-light-primary">Autres champs du ticket</summary>
        <code>id, priority, url, board_url, branch_name, assignee_id, blocked_by, dispatchable, native_ref, created_at, updated_at</code>
        <p>Certains champs sont vides selon la source. Une variable inconnue fait échouer le rendu.</p>
      </details>
    </div>
  );
}

export function PromptHelp() {
  return (
    <Help title="Aide aux prompts · Valeurs par défaut et variables">
      <p>Une <strong>source</strong> relie des tickets à un dépôt. À sa création, Dark Factory écrit des consignes dans son fichier Markdown, après la configuration YAML. Elles demandent généralement d’implémenter le ticket, de vérifier les changements et de résumer le travail.</p>
      <p><strong>Champ vide.</strong> Le profil suit les consignes de la source du ticket. Le même agent peut ainsi travailler sur deux projets avec des consignes différentes. Ouvrez « Voir le prompt par défaut » sous le champ pour lire le texte exact.</p>
      <p><strong>Champ rempli.</strong> Si vous écrivez « Propose un plan pour {'{{ issue.title }}'} », l’agent reçoit cette consigne à la place du texte de la source. Cochez « Inclure les instructions de la source » pour placer le texte de la source avant celui du profil.</p>
      <p><strong>Étape de workflow YAML.</strong> Par défaut, seul le <code>prompt</code> de l’étape est utilisé. Avec <code>inherit_prompt: true</code>, le prompt effectif du profil le précède.</p>
      <details>
        <summary className="cursor-pointer text-light-primary">Et si le fichier de la source ne contient aucune consigne ?</summary>
        <p>Si le fichier est valide et son texte vide, Dark Factory utilise <code>{'You are working on {{ issue.identifier }}: {{ issue.title }}'}</code>.</p>
      </details>
      <Variables ticket="issue" />
      <Example title="Exemple de prompt" code={`Analyse {{ issue.identifier }} — {{ issue.title }}.
{{ issue.description }}
Propose trois vérifications pour ce ticket.`} />
    </Help>
  );
}

export function developmentWorkflow(profile: string, structured = false) {
  const agent = JSON.stringify(profile);
  return `id: ${structured ? 'livraison-json' : 'livraison'}
steps:
  plan:
    type: acp
    profile: ${agent}
    prompt: |
      Propose un plan sans modifier le code.
      {{ ticket.title }}
      {{ ticket.description }}${structured ? `
    outputs:
      actions: string
      risques: list[string]` : ''}

  implementation:
    type: acp
    profile: ${agent}
    inherit_prompt: false  # true pour inclure les consignes du profil
    depends_on: [plan]
    prompt: |
      Implémente ce plan et ajoute les tests nécessaires.
      ${structured ? `{{ results.plan.actions }}
      Risques à couvrir : {{ results.plan.risques | json }}` : '{{ results.plan }}'}
      Résume les modifications.

  tests:
    type: python
    function: run_tests
    depends_on: [implementation]

  revue_qualite:
    type: acp
    profile: ${agent}
    depends_on: [tests]
    prompt: |
      Examine le diff sans modifier le code. Vérifie la conformité
      au ticket, les régressions et les tests manquants.
      Ticket : {{ ticket.title }} — {{ ticket.description }}
      Modifications : {{ results.implementation }}
      Tests réussis : {{ results.tests.passed }}
      Détail : {{ results.tests.checks | json }}
      Indique les problèmes bloquants et donne ton verdict.`;
}

export function WorkflowHelp({ profile }: { profile?: string }) {
  const agent = profile || 'dcode';
  return (
    <Help title="Aide aux workflows · Plan → Implémentation → Tests → Revue qualité">
      <p>Donnez un <code>id</code> au workflow et nommez chaque étape sous <code>steps</code>. Avec <code>depends_on: [plan]</code>, l’implémentation attend le plan et peut lire sa réponse.</p>
      <strong>Les quatre types d’étapes</strong>
      <ul className="list-disc pl-5 space-y-1">
        <li><code>type: acp</code> lance un agent. Indiquez son <code>profile</code> et un <code>prompt</code> obligatoire. Par défaut, seul le prompt de l’étape s’applique. Avec <code>inherit_prompt: true</code>, l’étape ajoute ses consignes après celles du profil, qui peut lui-même inclure la source. Un profil vide transmet les instructions de la source. <code>skills: [spec-plan]</code> complète les skills du profil. Demandez leur utilisation dans le prompt.</li>
        <li><code>type: python</code> appelle une fonction intégrée. Utilisez <code>function: run_tests</code> pour les tests ou <code>function: get_git_diff</code> pour les modifications Git.</li>
        <li><code>type: command</code> exécute une commande. Donnez le programme et ses arguments dans une liste, par exemple <code>command: [git, status, --short]</code>. Un code de sortie non nul arrête le workflow.</li>
        <li><code>type: approval</code> demande une décision sur un titre (<code>title</code>) et un <code>prompt</code> Markdown. <code>artifacts_from: [analyse]</code> montre les documents d’une étape déclarée en amont.</li>
      </ul>
      <p>Pour joindre un document à une étape ACP, Python ou commande, ajoutez <code>artifacts: [&#123;path: README.md&#125;]</code>. Pour un dossier, précisez aussi son <code>entrypoint</code>.</p>
      <p><strong>Avant de lancer</strong> · {profile ? <>Vérifiez que le profil <code>{agent}</code> convient pour ces étapes.</> : <>Remplacez <code>dcode</code> par un profil enregistré.</>} Pour <code>run_tests</code>, définissez au moins une commande dans le YAML du fichier de la source, par exemple <code>validation: [[npm, test]]</code> pour un projet npm. Sans commande, l’étape échoue.</p>
      <p>Copiez un exemple dans l’éditeur, enregistrez puis choisissez son identifiant sur un ticket. Dans Exécutions, ouvrez chaque étape pour voir sa réponse.</p>
      <p><strong>Texte libre.</strong> Sans <code>outputs</code>, <code>{'{{ results.plan }}'}</code> contient toute la réponse du planificateur. Si les tests échouent, <code>passed</code> vaut <code>false</code> et la revue peut en expliquer la cause.</p>
      <Example title="1. Transmettre le plan en texte libre" code={developmentWorkflow(agent)} />
      <details>
        <summary className="cursor-pointer font-medium text-light-primary">2. Séparer les actions et les risques avec outputs</summary>
        <p className="my-gutter-sm">Le même workflow demande cette fois un objet JSON au planificateur. Par exemple, <code>{'{"actions":"Corriger le calcul","risques":["Arrondis"]}'}</code>. Dark Factory vérifie les champs et leurs types. L’étape suivante lit les actions avec <code>{'{{ results.plan.actions }}'}</code> et la liste des risques avec <code>{'{{ results.plan.risques | json }}'}</code>.</p>
        <Example title="Plan avec sorties structurées" code={developmentWorkflow(agent, true)} />
      </details>
      <details>
        <summary className="cursor-pointer text-light-primary">Variables, conditions et types de sortie</summary>
        <Variables ticket="ticket" />
        <p><code>issue</code> est un alias de <code>ticket</code>. <code>{'{{ workspace.path }}'}</code> donne le dossier de travail.</p>
        <p>Seules les dépendances directes et indirectes sont accessibles. Utilisez <code>{'{{ steps.tests }}'}</code> pour le statut et <code>{'{{ results.tests | json }}'}</code> pour tout le résultat.</p>
        <p>Pour lancer la revue uniquement si les tests réussissent, ajoutez <code>when: results.tests.passed</code> au même niveau que <code>depends_on</code>.</p>
        <p>Les champs de <code>outputs</code> acceptent <code>string, boolean, integer, number, object</code> et les listes comme <code>list[string]</code>.</p>
        <p>Pour une commande ou un diff Git dans une étape nommée <code>git</code>, utilisez <code>{'{{ results.git.output }}'}</code>.</p>
      </details>
    </Help>
  );
}
