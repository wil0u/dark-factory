import { useState } from 'react';
import { Field, inputClass, technicalInput } from '../../components/AddSourceForm';
import { Icon } from '../../components/Icon';
import type { AgentProfile, McpServer, SavedSecret, Settings } from '../../types/factory';
import { FeedbackLine, Section, secondaryButton, type Feedback } from './shared';

/** Agents whose ACP adapter does not hand the session's MCP servers to the model (see domain.py). */
const MCP_UNSUPPORTED_COMMANDS = ['pi-acp'];

export const forwardsMcp = (profile: AgentProfile) => {
  const executable = (profile.command[0] || '').split(/[\\/]/).pop()?.replace(/\.exe$/i, '') || '';
  return !MCP_UNSUPPORTED_COMMANDS.includes(executable);
};

const NAME = /^[A-Za-z0-9_.-]{1,64}$/;
const ENV_NAME = /^[A-Za-z_][A-Za-z0-9_]*$/;
const SECRET_REFERENCE = /^(keyring:[A-Za-z0-9_.-]{1,100}|\$[A-Za-z_][A-Za-z0-9_]*)$/;

const lines = (value: string) =>
  value
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);

/** "NAME=value" lines; returns the first invalid line instead when there is one. */
function pairs(value: string, check: (value: string) => boolean): Record<string, string> | string {
  const result: Record<string, string> = {};
  for (const line of lines(value)) {
    const at = line.indexOf('=');
    const key = line.slice(0, at).trim();
    const item = line.slice(at + 1).trim();
    if (at < 1 || !ENV_NAME.test(key) || !check(item)) return line;
    result[key] = item;
  }
  return result;
}

const FACTORY_SERVER = { name: 'dark-factory', command: 'dark-factory', args: 'mcp' };

interface McpSectionProps {
  /** The pending configuration: changes are saved from the page's save bar. */
  draft: Settings | null;
  savedSecrets: SavedSecret[];
  onDraft: (value: Settings) => void;
}

export function McpSection({ draft, savedSecrets, onDraft }: McpSectionProps) {
  const profiles = draft?.profiles ?? [];
  const [profileId, setProfileId] = useState('');
  const [name, setName] = useState('');
  const [command, setCommand] = useState('');
  const [args, setArgs] = useState('');
  const [env, setEnv] = useState('');
  const [secrets, setSecrets] = useState('');
  const [feedback, setFeedback] = useState<Feedback>(null);
  const target = profiles.find((profile) => profile.id === profileId) ?? profiles[0];
  const podman = draft?.execution_mode === 'podman';

  const updateProfile = (id: string, servers: McpServer[]) => {
    if (!draft) return;
    onDraft({
      ...draft,
      profiles: draft.profiles.map((profile) => (profile.id === id ? { ...profile, mcp_servers: servers } : profile)),
    });
  };

  const add = () => {
    if (!target) return;
    const plain = pairs(env, (value) => !value.includes('\0'));
    const secret = pairs(secrets, (value) => SECRET_REFERENCE.test(value));
    const fail = (text: string) => setFeedback({ type: 'error', message: text });
    if (!NAME.test(name.trim())) return fail('Nom invalide : lettres, chiffres, « . », « - » et « _ », 64 caractères au plus.');
    if ((target.mcp_servers ?? []).some((server) => server.name === name.trim()))
      return fail(`Le profil ${target.id} a déjà un serveur nommé ${name.trim()}.`);
    if (!command.trim()) return fail('La commande est obligatoire.');
    if (typeof plain === 'string') return fail(`Variable invalide : « ${plain} ». Format : NOM=valeur.`);
    if (typeof secret === 'string')
      return fail(`Secret invalide : « ${secret} ». Format : NOM=keyring:nom ou NOM=$VARIABLE, jamais la valeur elle-même.`);
    const server: McpServer = { name: name.trim(), command: command.trim(), args: lines(args), env: plain, secret_env: secret };
    updateProfile(target.id, [...(target.mcp_servers ?? []), server]);
    setName('');
    setCommand('');
    setArgs('');
    setEnv('');
    setSecrets('');
    setFeedback({ type: 'success', message: `${server.name} ajouté au profil ${target.id}. Enregistrez la configuration pour l'appliquer.` });
  };

  const prefillFactory = () => {
    setName(FACTORY_SERVER.name);
    setCommand(FACTORY_SERVER.command);
    setArgs(FACTORY_SERVER.args);
    setFeedback(null);
  };

  return (
    <>
      <Section
        id="sec-mcp-servers"
        title="Serveurs MCP des agents"
        description="Outils supplémentaires donnés à l'agent pour chaque exécution : documentation, base de données, observabilité… L'agent démarre lui-même ces serveurs (stdio) au début de sa session."
      >
        {!profiles.length ? (
          <p className="font-body text-body-sm text-light-on-surface-variant">Aucun profil configuré.</p>
        ) : (
          <ul aria-label="Serveurs MCP par profil" className="flex flex-col gap-gutter-md">
            {profiles.map((profile) => {
              const servers = profile.mcp_servers ?? [];
              return (
                <li key={profile.id} className="border border-light-outline-variant rounded">
                  <div className="px-gutter-md py-gutter-sm flex flex-wrap items-center justify-between gap-gutter-md border-b border-light-outline-variant bg-light-surface-container-low">
                    <span className="font-mono text-mono-sm text-light-on-surface font-medium">{profile.id}</span>
                    <span className="font-body text-body-sm text-light-on-surface-variant">
                      {servers.length ? `${servers.length} serveur${servers.length > 1 ? 's' : ''}` : 'Aucun serveur MCP'}
                    </span>
                  </div>
                  {servers.length > 0 && !forwardsMcp(profile) && (
                    <div role="alert" className="flex items-start gap-gutter-sm px-gutter-md py-gutter-sm bg-status-attention-bg text-status-attention-fg">
                      <Icon name="warning" className="mt-0.5" />
                      <p className="font-body text-body-sm">
                        Cet agent ({profile.command[0]}) ne transmet pas les serveurs MCP au modèle : ils ne seront pas utilisés.
                      </p>
                    </div>
                  )}
                  {servers.length > 0 && (
                    <ul aria-label={`Serveurs MCP de ${profile.id}`} className="divide-y divide-light-outline-variant">
                      {servers.map((server) => (
                        <li key={server.name} className="px-gutter-md py-gutter-sm flex flex-wrap items-start justify-between gap-gutter-md">
                          <div className="flex flex-col gap-gutter-xs min-w-0">
                            <span className="font-body text-body-md text-light-on-surface font-medium">{server.name}</span>
                            <span className="font-mono text-mono-xs text-light-on-surface-variant break-all">
                              {[server.command, ...(server.args ?? [])].join(' ')}
                            </span>
                            {Object.keys({ ...server.env, ...server.secret_env }).length > 0 && (
                              <span className="font-mono text-mono-xs text-light-on-surface-variant break-all">
                                {[
                                  ...Object.entries(server.env ?? {}).map(([key, value]) => `${key}=${value}`),
                                  ...Object.entries(server.secret_env ?? {}).map(([key, ref]) => `${key} ← ${ref}`),
                                ].join(' · ')}
                              </span>
                            )}
                          </div>
                          <button
                            type="button"
                            aria-label={`Retirer ${server.name} du profil ${profile.id}`}
                            onClick={() => updateProfile(profile.id, servers.filter((item) => item.name !== server.name))}
                            className={secondaryButton}
                          >
                            Retirer
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </li>
              );
            })}
          </ul>
        )}

        <p className="font-body text-body-sm text-light-on-surface-variant">
          {podman
            ? "Mode isolé : la commande doit exister dans l'image du profil (chemin absolu conseillé)."
            : "Mode local : la commande doit être dans le PATH du poste ; un serveur introuvable est écarté et signalé dans l'activité de l'exécution."}{' '}
          Modifier les serveurs d&apos;un profil invalide les tickets acceptés mais pas encore lancés.
        </p>
      </Section>

      {target && (
        <Section
          id="sec-mcp-add"
          title="Ajouter un serveur MCP"
          description="Les secrets restent dans le coffre : seule leur référence est enregistrée, la valeur est résolue au lancement puis masquée dans les journaux."
        >
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-gutter-md">
            <Field id="mcp-profile" label="Profil">
              <select id="mcp-profile" value={target.id} onChange={(e) => setProfileId(e.target.value)} className={inputClass}>
                {profiles.map((profile) => (
                  <option key={profile.id} value={profile.id}>
                    {profile.id}
                  </option>
                ))}
              </select>
            </Field>
            <Field id="mcp-name" label="Nom" hint="Le nom sous lequel l'agent voit le serveur.">
              <input {...technicalInput} id="mcp-name" value={name} onChange={(e) => setName(e.target.value)} className={inputClass} />
            </Field>
            <Field id="mcp-command" label="Commande" hint="L'exécutable seul, par exemple npx ou /usr/local/bin/mcp-grafana.">
              <input {...technicalInput} id="mcp-command" value={command} onChange={(e) => setCommand(e.target.value)} className={inputClass} />
            </Field>
            <Field id="mcp-args" label="Arguments" hint="Un par ligne.">
              <textarea {...technicalInput} id="mcp-args" rows={3} value={args} onChange={(e) => setArgs(e.target.value)} className={inputClass} />
            </Field>
            <Field id="mcp-env" label="Variables" hint="NOM=valeur, une par ligne. Jamais de token ici.">
              <textarea {...technicalInput} id="mcp-env" rows={3} value={env} onChange={(e) => setEnv(e.target.value)} className={inputClass} />
            </Field>
            <Field
              id="mcp-secrets"
              label="Variables secrètes"
              hint={`NOM=keyring:nom (secret enregistré dans l'onglet Secrets) ou NOM=$VARIABLE.${
                savedSecrets.length ? ' Enregistrés : ' + savedSecrets.map((secret) => secret.name).join(', ') + '.' : ''
              }`}
            >
              <textarea {...technicalInput} id="mcp-secrets" rows={3} value={secrets} onChange={(e) => setSecrets(e.target.value)} className={inputClass} />
            </Field>
          </div>
          <FeedbackLine feedback={feedback} />
          <div className="flex flex-wrap items-center gap-gutter-sm">
            <button type="button" onClick={add} className={secondaryButton}>
              Ajouter au profil {target.id}
            </button>
          </div>
        </Section>
      )}

      <Section
        id="sec-mcp-factory"
        title="Serveur MCP de Dark Factory"
        description="Dark Factory est aussi un serveur MCP, en lecture seule : tickets suivis, leur statut, leurs plans et les exécutions des agents (rapport final, validations, fichiers modifiés)."
      >
        <div className="flex flex-col gap-gutter-sm">
          <p className="font-body text-body-sm text-light-on-surface">Depuis Claude Code sur ce poste :</p>
          <pre className="p-gutter-md rounded border border-light-outline-variant bg-light-surface-container-low font-mono text-mono-xs whitespace-pre-wrap break-all">
            claude mcp add dark-factory -- dark-factory mcp
          </pre>
          <p className="font-body text-body-sm text-light-on-surface">Depuis Claude Desktop (claude_desktop_config.json) :</p>
          <pre className="p-gutter-md rounded border border-light-outline-variant bg-light-surface-container-low font-mono text-mono-xs whitespace-pre-wrap break-all">
            {JSON.stringify({ mcpServers: { 'dark-factory': { command: 'dark-factory', args: ['mcp'] } } }, null, 2)}
          </pre>
          <p className="font-body text-body-sm text-light-on-surface-variant">
            Ajoutez <span className="font-mono">--data-dir</span> si l&apos;application utilise un autre dossier de données. En mode local,
            un agent peut aussi le recevoir pour consulter le plan validé, les tickets liés et ses exécutions précédentes.
          </p>
        </div>
        {target && !podman && (
          <div>
            <button type="button" onClick={prefillFactory} className={secondaryButton}>
              Le proposer aux agents
            </button>
          </div>
        )}
      </Section>
    </>
  );
}
