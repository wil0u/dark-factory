# Configuration et contrats

## Application

L’éditeur Configuration utilise le schéma `Settings` :

- `execution_mode` : `local` (défaut, y compris si absent dans une ancienne configuration) ou `podman`. Le sélecteur visuel et l’éditeur JSON modifient le même champ. Enregistrer avant le diagnostic.
- `sources[]` : `id` unique, `workflow` chemin absolu, `repository` chemin du dépôt, `base_ref` (défaut `HEAD`), `profile` (défaut `dcode`).
- `profiles[]` : `id` unique, `image`, `command` tableau d’arguments sans shell, `secret_env` mapping variable du modèle → référence de secret, `memory_mb` (4096), `cpus` (2), `pids` (512), `mcp_servers` (voir ci-dessous).
- `max_concurrent_agents` : plafond global, défaut 2.
- `distribution` : nom de la distribution WSL, défaut `DarkFactory`.

En mode local, `command` désigne un exécutable installé sur le poste ; `image`, `memory_mb`, `cpus`, `pids` et `distribution` ne sont utilisés que par Podman. Le diagnostic local vérifie Git, les commandes des profils, les dépôts et Bash si un workflow utilise des hooks. Il ne lance jamais WSL/Podman. Les commandes reçoivent un environnement filtré, les chemins de configuration utilisateur et les secrets explicitement attachés au profil.

Chaque tâche locale utilise une branche `dark-factory/<namespace>/<clé-unique>` et un worktree sous `<data-dir>/worktrees/<identité-dépôt>/<clé-unique>`. Les fichiers sont séparés, l’historique Git est partagé. Les reprises et corrections gardent leur worktree, leur branche et leur baseline. À la clôture du ticket, le worktree est retiré après actualisation des exports ; branche et exports restent disponibles. La validation locale seule ne déclenche pas ce nettoyage.

Chaque exécution conserve son `execution_mode`. Les anciennes exécutions réelles sans ce champ appartiennent à Podman ; elles ne sont pas converties en worktrees. Après changement de mode, utiliser « Nouveau lancement dans le mode actuel » : les résultats historiques restent accessibles. Les accords en file devenus incompatibles sont invalidés avant lancement.

### Serveurs MCP des agents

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

### Serveur MCP de Dark Factory

`dark-factory mcp [--data-dir <dossier>]` expose le journal local en MCP sur stdio, en lecture seule (connexion SQLite `mode=ro`, aucun fichier créé ni log écrit) :

| Outil | Résultat |
|---|---|
| `list_tickets` | Tickets suivis et visibles, filtrables par `status`, `source`, `query` ; `limit` (50) |
| `get_ticket` | Un ticket par ID ou identifiant (`#12`, `PROJ-4`) : description, labels, bloqueurs, plans, exécutions |
| `get_plan` | Le plan d’un ticket (`ticket`) ou un plan précis (`plan_id`, `version`) : par défaut la version validée, sinon le dernier brouillon, avec son statut |
| `get_run` | Une exécution : statut, erreur, correction, rapport final, validations, fichiers modifiés, dernières activités |

Il peut tourner à côté de l’application ouverte. Claude Code : `claude mcp add dark-factory -- dark-factory mcp`. Claude Desktop : `{"mcpServers": {"dark-factory": {"command": "dark-factory", "args": ["mcp"]}}}`. En local, un profil peut aussi le déclarer dans `mcp_servers` pour qu’un agent consulte les tickets liés et ses exécutions précédentes. La création de tickets (après le lot 2) et la lecture des logs viendront avec leurs lots ; l’écriture devra être activée explicitement.

Les settings sont locaux à SQLite, les politiques et prompts sont versionnés dans `WORKFLOW.md`. Un workflow invalide expose une erreur et bloque le dispatch concerné sans arrêter les autres sources. Le rechargement est vérifié à chaque tick (0,5 s) et avant acceptation. Les changements de connexions via l’interface exigent l’arrêt des runs actifs.

## Workflow

Le front matter est un mapping YAML suivi d’un prompt Liquid strict (`issue`, `attempt` et `plan`). Une variable ou un filtre inconnu fait échouer la tentative. `plan` contient le plan validé avec lequel l’exécution a été lancée, et vaut `nil` sans plan : `{% if plan %}…{% endif %}` fonctionne. Si le prompt n’utilise pas `plan`, le plan validé est ajouté à la fin du premier tour. Les sections prises en charge :

| Section | Paramètres |
|---|---|
| `tracker` | `kind`, `provider`, `active_states`, `terminal_states`, `required_labels` |
| `polling` | `interval_ms`, défaut 30000 |
| `agent` | `handoff`, `max_turns`, `max_retry_backoff_ms`, limites globale/par état, délais de lecture/tour/stall. `turn_timeout_ms` borne la durée totale d’un tour ; `stall_timeout_ms` borne le silence de l’agent |
| `hooks` | `after_create`, `before_run`, `after_run`, `before_remove`, `timeout_ms` (défaut 60000, maximum 3600000 ; un dépassement donne l’erreur `hook_timeout`) |
| `validation` | Liste de commandes, chaque commande étant un tableau d’arguments |
| `validation_timeout_ms` | Délai par commande de validation, défaut 120000 |

Exemple :

```yaml
agent:
  handoff: local_review
  max_turns: 20
  max_concurrent_agents_by_state:
    active: 1
validation:
  - [python, -m, unittest, discover]
```

`after_create` et `before_run` bloquent la tentative en cas d’échec ; les autres hooks signalent leur échec sans masquer le résultat principal. Une validation en échec reste visible pour la revue, sans prétendre que le ticket est réussi. Les hooks s’exécutent avec Bash dans le worktree local ou le conteneur, sans injection des tokens du tracker. Le mode local Windows utilise Git Bash, jamais le lanceur Bash de WSL. Les validations utilisent des tableaux d’arguments et le répertoire réel de la tâche.

`handoff: tracker_state` poursuit la conversation jusqu’à perte d’éligibilité ou à la limite de tours, puis programme une continuation courte si nécessaire. Avec les adaptateurs V1 en lecture seule, l’opérateur ou un outil externe doit changer l’état du ticket. Le mode desktop `local_review` est recommandé.

## Azure DevOps

`kind: azure_devops`. Clés requises de `provider` : `url` (URL d’organisation), `project`, `team`, `board_id`, `backlog_id`, `token_ref`. Option : `active_columns` (noms natifs de colonnes ; liste vide = toutes).

Token personnel de l’utilisateur, permission de lecture des work items/boards (`vso.work`). L’identité provient de `connectionData.authorizedUser`. Le périmètre combine les area paths d’équipe, les types du backlog et les colonnes du board. Les états sont ceux des work items, distincts des colonnes. Ils doivent être configurés pour le process utilisé.

Lecture WIQL paginée par identifiant croissant, puis batches de 200 maximum. `id=ado:<hash-instance>:<work-item-id>`, identifiant humain qualifié et `native_ref` avec projet, work item et colonne. Les tags sont séparés par `;`, normalisés en minuscules ; la priorité native est conservée. Le lancement exige l’assignation à l’identité authentifiée et les colonnes configurées. Les relations de blocage complexes ne sont pas reconstruites : utiliser des labels/états d’éligibilité explicites.

- [REST WIQL 7.1](https://learn.microsoft.com/en-us/rest/api/azure/devops/wit/wiql/query-by-wiql?view=azure-devops-rest-7.1)
- [Lecture par lots](https://learn.microsoft.com/en-us/rest/api/azure/devops/wit/work-items/get-work-items-batch?view=azure-devops-rest-7.1)
- [Périmètre d’équipe](https://learn.microsoft.com/en-us/rest/api/azure/devops/work/teamfieldvalues/get?view=azure-devops-rest-7.1)

## GitLab

`kind: gitlab`. Clés requises : `url`, `project` (path `groupe/projet` ou ID), `board_id`, `token_ref`. Option : `active_columns` (labels des colonnes ; liste vide = toutes).

Token personnel avec accès de lecture API/profil (`read_api`/`read_user` selon l’instance). L’identité vient de `/api/v4/user`. États acceptés : `opened`, `closed`. Les labels des colonnes ne sont pas des états. Le scope du board conserve labels, milestone, assignee et poids ; les boards à filtre d’itération ou colonnes de statut ne sont pas pris en charge en V1 et sont refusés explicitement. Les boards de groupe ne sont pas pris en charge.

Pagination REST de 100 par page, échec atomique si une page échoue. `id=gl:<hash-instance>:<project-id>:<iid>` ; `native_ref` conserve projet/IID/board. Les assignations multiples sont acceptées si l’utilisateur courant en fait partie. La priorité est inconnue (`null`) ; les labels sont normalisés. Le flag de blocage fourni par l’API est respecté quand il existe.

- [Boards API](https://docs.gitlab.com/api/boards/)
- [Issues API](https://docs.gitlab.com/api/issues/)
- [Scopes des tokens](https://docs.gitlab.com/security/tokens/access_token_scopes/)

## GitHub

`kind: github`. Clés requises de `provider` : `repository` (`propriétaire/nom`), `token_ref`. Options : `publish_token_ref` (secret utilisé pour pousser la branche et créer la PR ; défaut : `token_ref`), `url` (défaut `https://api.github.com` ; pour GitHub Enterprise Server, `https://<hôte>/api/v3`), `active_labels` (labels rendant un ticket lançable ; liste vide = tous). Recommandé : un label dédié, par exemple `dark-factory`, pour ne confier à l’agent que les issues choisies explicitement.

Source : les issues d’un dépôt, sans board GitHub Projects en V1. Les pull requests renvoyées par l’API issues sont ignorées. États acceptés : `open`, `closed`.

Token *fine-grained* limité au dépôt, permission **Issues : lecture** (les métadonnées sont incluses) ; pour publier les PR depuis l’application, **Contents** et **Pull requests** en lecture et écriture. Un token *classic* doit avoir `repo` pour un dépôt privé. L’écriture ne sert qu’à l’action **Créer la PR** de l’opérateur. L’identité provient de `/user`.

Pagination de 100 par page via l’en-tête `Link`, limitée à l’hôte configuré ; échec atomique si une page échoue. `id=gh:<hash-instance>:<repository-id>:<numéro>` ; `native_ref` conserve dépôt, identifiant du dépôt et numéro. Le lancement exige que l’utilisateur authentifié fasse partie des assignés. La relecture par ID interroge chaque issue : une issue supprimée ou transférée (404, 410, 301) est traitée comme disparue. Un `403` avec `x-ratelimit-remaining: 0` est un dépassement de quota, réessayé après `x-ratelimit-reset`.

- [Issues API](https://docs.github.com/en/rest/issues/issues)
- [Pagination](https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api)
- [Limites de débit](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)

## Erreurs et secrets

Les adaptateurs exposent des erreurs `FactoryError` avec `code`, `message`, `retryable` et éventuellement `retry_after`. Catégories : configuration, authentification, HTTP, transport, payload, pagination, rate limit. `429` respecte `Retry-After`, plafonné à une heure. Un échec de réconciliation conserve les workers actifs ; un fetch candidat en échec ne lance rien.

Un record mal formé est omis et journalisé lors de la découverte, mais fait échouer la lecture par IDs : l’orchestrateur ne doit pas confondre malformation et disparition. Une requête avec une liste d’états/IDs vide ne fait aucun appel réseau.

Références : `$ENV_NAME` ou `keyring:nom`. Les valeurs littérales sont refusées. HTTPS est obligatoire, sauf `provider.allow_http: true` explicite pour un environnement de test. Les redirections HTTP ne sont pas suivies pour ne pas déplacer les credentials vers un autre hôte.

## API locale

Toutes les routes `/api/v1` nécessitent le cookie de session ou `Authorization: Bearer <jeton local>`.

- `GET /state`, `/issues`, `/issues/{id}`, `/runs`, `/runs/{id}`, `/settings`.
- `POST /issues/{id}/decision` : `{action, message?, plan_id?}` ; actions `approve`, `ignore`, `cancel`, `resume`, `correct`, `review`. `plan_id` (avec `approve`) lance l’implémentation avec ce plan, qui doit être validé et appartenir au ticket.
- Plans : `GET /plans` (filtre `?issue_id=`), `GET /plans/{id}` ; `POST /issues/{id}/plans` génère un nouveau plan ; `PUT /plans/{id}` `{content}` enregistre une version écrite à la main ; `POST /plans/{id}/revise` `{comment}` demande une nouvelle version à l’agent ; `POST /plans/{id}/validate` valide la dernière version d’un brouillon ; `POST /plans/{id}/cancel` arrête une génération. Statuts : `generating`, `draft`, `validated`, `obsolete`, `failed`. Une génération occupe une place d’agent (`max_concurrent_agents`) : sans place libre, l’erreur `agents_busy` est renvoyée.
- `POST /refresh` : déclencheur asynchrone coalescé ; `GET /events` : SSE avec reprise par `Last-Event-ID`.
- `GET /runs/{id}/diff`, `/runs/{id}/artifacts/{filename}` : diff et exports limités aux noms connus.
- `PUT /settings`, `POST /secrets` (écriture seule), `POST /doctor`.
- `POST /runs/{id}/pull-request` : publie le dernier run d’un ticket GitHub en attente de revue ou validé, en mode local : commit des changements restants, push de la branche de tâche avec le secret de publication (en-tête HTTP passé par l’environnement, aides d’identification de l’utilisateur désactivées, hooks désactivés), puis création ou reprise de la PR. Renvoie le run avec `pull_request` (`url`, `number`, `branch`, `base`, `head_sha`, `published_at`).
- `GET /secrets` : noms des secrets enregistrés par l’application ou référencés par une source, présence dans le coffre et sources qui les utilisent ; `GET /secrets/{nom}` : présence d’un nom. Aucune valeur n’est renvoyée.
- `POST /sources/check` et `POST /sources` : ajout guidé d’une source (`id`, `kind`, `repository` local, `base_ref`, `agent`, `token_name`, `token?`, `provider`, `active_states`, `terminal_states`, `active_filter`). La vérification utilise le token saisi sans l’enregistrer. La création vérifie le dépôt local et la branche de base, enregistre le token, écrit `<data-dir>/workflows/<id>.md`, ajoute le profil d’agent s’il manque, puis enregistre la source. Les états sont déduits pour GitHub et GitLab, à fournir pour Azure DevOps.
- `GET /connections/{source-id}/boards` : identité et découverte des boards.
- `GET /{issue_identifier}` : alias de lecture recommandé par la spec, après les routes réservées.

Les erreurs métier utilisent `{error:{code,message,retryable}}`. Les erreurs de validation de schéma FastAPI utilisent HTTP 422. Aucun serveur distant multi-utilisateur n’est fourni.

`GET /state` expose `execution_mode`. Les nouvelles exécutions exposent aussi ce champ ; leur `workspace` comporte `branch` et `repository` pour le mode local. Après nettoyage, `workspace` devient `null`, `workspace_removed` vaut `true` et la branche reste consultable dans les artefacts. Aucun changement de route n’est nécessaire.
