# Serveurs et outils MCP

[Accueil](../README.md) · [Documentation](README.md) · Configurer un projet

ACP relie Dark Factory à l’agent. MCP relie ensuite l’agent à des outils. Dark Factory peut lui-même servir d’outil, par exemple pour consulter un plan depuis Claude Code.

| Besoin | Arguments de `dark-factory` | Accès |
| --- | --- | --- |
| [Consulter le journal](#serveur-mcp-de-dark-factory) | `mcp` | Lecture seule |
| Créer un ticket | `mcp --allow-write` | Création sur la source, tags déclencheurs interdits |
| [Écrire sur le ticket courant](#écrire-sur-le-ticket-courant) | `mcp --ticket-action add_comment` ou `update_description` | Exécution automatique approuvée uniquement |

## Serveurs MCP des agents

`profiles[].mcp_servers[]` déclare les serveurs MCP (stdio) donnés à l’agent à chaque session ACP (`session/new`). L’onglet Configuration › MCP les édite.

- `name` : unique dans le profil, lettres, chiffres, `.`, `-`, `_`.
- `command` : l’exécutable seul. En local, il est cherché dans le `PATH` de l’agent puis transmis en chemin absolu, comme ACP le demande ; introuvable, le serveur est écarté et l’événement `mcp_servers_skipped` l’indique dans l’activité de l’exécution. En Podman, la commande doit exister dans l’image du profil (chemin absolu conseillé) : elle est transmise telle quelle.
- `args` : tableau d’arguments.
- `env` : valeurs en clair, jamais de token.
- `secret_env` : variable → référence `keyring:nom` ou `$VARIABLE`, résolue au lancement ; la valeur est masquée dans l’activité et le rapport final, comme les secrets du profil.

```json
{"id": "claude", "command": ["claude-agent-acp"], "mcp_servers": [
  {"name": "sentry", "command": "npx", "args": ["-y", "@sentry/mcp-server"],
   "secret_env": {"SENTRY_ACCESS_TOKEN": "keyring:sentry"}}
]}
```

Les sessions de planification reçoivent aussi ces serveurs ; leur client en lecture seule refuse les appels qui demandent une autre permission que la lecture. Les serveurs font partie du profil capturé à l’acceptation : les modifier invalide les tickets acceptés pas encore lancés. Pi (`pi-acp`) ne transmet pas les serveurs MCP au modèle : l’interface, le diagnostic et l’activité de l’exécution le signalent. Seul le transport stdio est proposé ; HTTP et SSE dépendent des capacités annoncées par chaque agent.

## Serveur MCP de Dark Factory

`dark-factory mcp [--data-dir <dossier>]` expose le journal local en MCP sur stdio, en lecture seule (connexion SQLite `mode=ro`, aucun fichier créé ni log écrit) :

| Outil | Résultat |
|---|---|
| `list_tickets` | Tickets suivis et visibles, filtrables par `status`, `source`, `query` ; `limit` (50) |
| `get_ticket` | Un ticket par ID ou identifiant (`#12`, `PROJ-4`) : description, labels, bloqueurs, plans, exécutions |
| `get_plan` | Le plan d’un ticket (`ticket`) ou un plan précis (`plan_id`, `version`) : par défaut la version validée, sinon le dernier brouillon, avec son statut |
| `get_run` | Une exécution : statut, erreur, correction, rapport final, validations, fichiers modifiés, dernières activités |
| `create_ticket` | Avec `--allow-write` seulement : ouvre un ticket (`title`, `description` en Markdown, `labels`, `source`, facultative s’il n’y a qu’une source) sur le tracker de la source |

Il peut tourner à côté de l’application ouverte. Claude Code : `claude mcp add dark-factory -- dark-factory mcp`. Claude Desktop : `{"mcpServers": {"dark-factory": {"command": "dark-factory", "args": ["mcp"]}}}`. En local, un profil peut aussi le déclarer dans `mcp_servers` pour qu’un agent consulte les tickets liés et ses exécutions précédentes. L’écriture s’active explicitement : `dark-factory mcp --allow-write` ajoute `create_ticket` (sans ce drapeau, l’outil n’est pas proposé et un appel est refusé). Le ticket est créé directement sur le tracker avec le jeton de la source ; le journal n’est pas modifié et l’application l’affiche à sa prochaine actualisation. Les tags de déclenchement sont interdits à `create_ticket`, et les configurations où un tag déclencheur est aussi ajouté implicitement sont refusées. La création manuelle depuis l’interface peut toujours choisir explicitement un tag déclencheur. Les sources de démo ne créent des tickets que depuis l’application.

## Écrire sur le ticket courant

Pour GitHub, GitLab et Azure DevOps, un profil sélectionné par [tag](AUTOMATISATION.md) peut demander une opération précise. Exemple d’entrée dans `mcp_servers` pour un profil qui commente le ticket en mode local, avec `dark-factory` disponible dans le PATH.

```json
{
  "name": "ticket",
  "command": "dark-factory",
  "args": ["mcp", "--ticket-action", "add_comment"]
}
```

- `add_comment` ajoute le Markdown fourni. Pour un profil de planification, demandez dans le prompt un titre suivi d’une ligne vide.
- `update_description` remplace **toute la description**. Donnez cette permission uniquement si le profil doit réécrire le ticket.

L’agent fournit uniquement `content`. Dark Factory ajoute `--run-id` et déduit le ticket de l’exécution. Le serveur dédié expose uniquement les opérations déclarées. Répétez `--ticket-action` pour en autoriser plusieurs. Ne le combinez pas avec `--allow-write`.

Avant chaque écriture, le serveur vérifie que l’exécution automatique est active, que le profil, le routage et le workflow correspondent à l’accord et que le ticket relu est inchangé et toujours éligible. Une opération ne peut réussir qu’une fois par session MCP. Le serveur dédié est écarté pour un lancement manuel ou une génération de plan.

Sous Linux, si ACP démarre le serveur sans `DBUS_SESSION_BUS_ADDRESS`, celui-ci cherche le bus de session dans `XDG_RUNTIME_DIR` ou `/run/user/<uid>` pour retrouver le trousseau.

---

[Démarrage automatique par tags](AUTOMATISATION.md) · [Sommaire](README.md)
