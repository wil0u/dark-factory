# Configuration et contrats

## Application

L’éditeur Configuration utilise le schéma `Settings` :

- `execution_mode` : `local` (défaut, y compris si absent dans une ancienne configuration) ou `podman`. Le sélecteur visuel et l’éditeur JSON modifient le même champ. Enregistrer avant le diagnostic.
- `sources[]` : `id` unique, `workflow` chemin absolu, `repository` chemin du dépôt, `base_ref` (défaut `HEAD`), `profile` (défaut `dcode`), `auto_launch_rules` (règles de démarrage par tag, défaut `[]`), `auto_approve_labels` (ancien format toujours accepté). Voir « Démarrage automatique par tags ».
- `profiles[]` : `id` unique, `image`, `command` tableau d’arguments sans shell, `secret_env` mapping variable du modèle → référence de secret, `memory_mb` (4096), `cpus` (2), `pids` (512), `mcp_servers` (voir ci-dessous), `models` (modèles proposés dans l’interface), `default_model` (modèle utilisé quand aucun n’est choisi au lancement), `model_arg` (arguments qui choisissent le modèle, par exemple `["--model", "{model}"]`). Voir « Choix du modèle ».
- `max_concurrent_agents` : plafond global, défaut 2.
- `distribution` : nom de la distribution WSL, défaut `DarkFactory`.

En mode local, `command` désigne un exécutable installé sur le poste ; `image`, `memory_mb`, `cpus`, `pids` et `distribution` ne sont utilisés que par Podman. Le diagnostic local vérifie Git, les commandes des profils, les dépôts et Bash si un workflow utilise des hooks. Il ne lance jamais WSL/Podman. Les commandes reçoivent un environnement filtré, les chemins de configuration utilisateur et les secrets explicitement attachés au profil.

### Prompt des profils ACP

Dans **Configuration → Agents et exécution**, ouvrez le prompt d’un workflow pour le consulter ou le copier dans le profil. Le champ `profiles[].prompt` remplace le modèle Liquid de la source pour le premier tour d’une exécution et pour le texte de la tâche en planification. Il accepte `issue`, `attempt` et `plan`. Videz le champ pour réutiliser le prompt de chaque source.

### Connexion des agents

Le diagnostic distingue la présence de l’exécutable et la connexion de l’agent.
Pour Claude ACP local, il interroge le CLI fourni avec l’adaptateur via
`--cli auth status --json`, avec le même environnement et les mêmes secrets que
les exécutions. Aucun prompt ni appel au modèle n’est envoyé. Un profil utilisé
dont la connexion manque rend le diagnostic non prêt ; un profil inutilisé ne
bloque pas les autres sources. Une vérification indisponible ou un autre agent
est explicitement indiqué comme « connexion non vérifiée », sans certifier sa connexion.
Le statut du CLI ne garantit pas les droits, le quota ou la disponibilité du service distant.

Lorsqu’un ticket ou un plan échoue avec `agent_auth_required`, l’interface affiche
une aide en français. Pour une commande Claude ACP reconnue, elle propose la
commande de connexion correspondant au profil (y compris les chemins Windows),
un bouton pour la copier et **Vérifier la connexion**. L’utilisateur effectue
la connexion dans son terminal et son navigateur, puis relance explicitement
le ticket ou le plan. L’application ne collecte pas ses identifiants et ne lance
pas une connexion ou une tâche automatiquement.

Les vérifications sont accessibles via `GET /api/v1/profiles/{id}/authentication`
et `GET /api/v1/sources/{id}/authentication`, avec la session locale habituelle.
Elles renvoient uniquement le statut (`authenticated`, `required`, `unknown`,
`missing_secret`), le profil, un message, la date de vérification et, si connue,
la commande de connexion ; aucune sortie brute du CLI ni donnée de compte.
En mode Podman, le diagnostic de connexion sur l’hôte n’est pas utilisé : il
faut vérifier les identifiants dans l’environnement isolé.

### Espaces de travail et changements de mode

Chaque tâche locale utilise une branche `dark-factory/<namespace>/<clé-unique>` et un worktree sous `<data-dir>/worktrees/<identité-dépôt>/<clé-unique>`. Les fichiers sont séparés, l’historique Git est partagé. Les reprises et corrections gardent leur worktree, leur branche et leur baseline. À la clôture du ticket, le worktree est retiré après actualisation des exports ; branche et exports restent disponibles. La validation locale seule ne déclenche pas ce nettoyage.

À la sélection du ticket et au retour au premier plan, Dark Factory compare en arrière-plan le worktree local au dernier export. Si le diff est obsolète, un bandeau orange indique « Le worktree a été modifié ». Les exports restent inchangés jusqu’au clic sur **Actualiser le diff** sur la fiche du ticket. Dark Factory recalcule le patch et la liste des fichiers depuis la base de départ, y compris les fichiers non suivis que Git n’ignore pas. Le bundle contient les commits. L’index de travail reste intact. Si le contenu ou le commit de tête a changé, une validation précédente repasse en attente de relecture. Le rapport et les tests restent ceux de l’exécution initiale.

La validation locale et la publication d’une PR vérifient que le worktree correspond encore au dernier export. En cas de divergence ou pour une ancienne exécution sans empreintes Git, actualisez le diff et relisez-le avant de réessayer.

Chaque exécution conserve son `execution_mode`. Les anciennes exécutions réelles sans ce champ appartiennent à Podman ; elles ne sont pas converties en worktrees. Après changement de mode, utiliser « Nouveau lancement dans le mode actuel » : les résultats historiques restent accessibles. Les accords en file devenus incompatibles sont invalidés avant lancement.

### Serveurs MCP des agents

Pour une exécution automatique, les labels sélectionnent le profil. Le profil déclare ses droits sur le ticket courant dans les arguments du serveur MCP Dark Factory. Chaque opération reçoit uniquement `content`, le Markdown complet rédigé selon le prompt, titre compris.

- Le profil `refine` utilise `["mcp", "--ticket-action", "update_description"]` pour remplacer la description entière.
- Le profil `plan` utilise `["mcp", "--ticket-action", "add_comment"]`. Son prompt demande de commencer le commentaire par `## Plan d’implémentation proposé`, suivi d’une ligne vide.

Le serveur dédié expose uniquement les opérations déclarées (option répétable). Dark Factory ajoute l’identifiant d’exécution au lancement. Le serveur vérifie le profil approuvé et relit le ticket avant chaque écriture. Une même opération ne peut réussir qu’une fois par session MCP.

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
| `create_ticket` | Avec `--allow-write` seulement : ouvre un ticket (`title`, `description` en Markdown, `labels`, `source`, facultative s’il n’y a qu’une source) sur le tracker de la source |

Il peut tourner à côté de l’application ouverte. Claude Code : `claude mcp add dark-factory -- dark-factory mcp`. Claude Desktop : `{"mcpServers": {"dark-factory": {"command": "dark-factory", "args": ["mcp"]}}}`. En local, un profil peut aussi le déclarer dans `mcp_servers` pour qu’un agent consulte les tickets liés et ses exécutions précédentes. L’écriture s’active explicitement : `dark-factory mcp --allow-write` ajoute `create_ticket` (sans ce drapeau, l’outil n’est pas proposé et un appel est refusé). Le ticket est créé directement sur le tracker avec le jeton de la source ; le journal n’est pas modifié et l’application l’affiche à sa prochaine actualisation. Les tags de déclenchement sont interdits à `create_ticket`, et les configurations où un tag déclencheur est aussi ajouté implicitement sont refusées. La création manuelle depuis l’interface peut toujours choisir explicitement un tag déclencheur. Les sources de démo ne créent des tickets que depuis l’application.

### Choix du modèle

Le modèle se choisit au lancement, à la reprise et à la correction (sélecteur « Modèle » de la fiche ticket). Sans choix, l’exécution utilise `default_model` du profil (réglable dans la carte de la source, « Modèle par défaut »), sinon le modèle par défaut de l’agent. Une reprise ou une correction garde le modèle de l’exécution précédente, sauf choix contraire.

Un plan a ses propres modèles, distincts de celui de l’implémentation : par exemple un modèle fort pour planifier et un modèle rapide pour coder. Le sélecteur « Modèle du plan » choisit celui de la génération, et une révision garde celui de la génération précédente sauf choix contraire. « Modèle d’implémentation » choisit celui de l’exécution lancée avec le plan. Chaque version du plan garde le modèle qui l’a écrite (aucun pour une version écrite à la main).

Deux façons de transmettre le modèle à l’agent :

- **Par la ligne de commande** : si le profil déclare `model_arg`, ces arguments, où `{model}` est remplacé, sont ajoutés à la fin de `command`. Exemple dcode : `"command": ["dcode", "--acp"], "model_arg": ["--model", "{model}"], "models": ["anthropic:claude-sonnet-5"]`. Retirer alors `--model` de `command`.
- **Par ACP** : sinon, Dark Factory lit l’option de session de catégorie `model` que l’agent annonce (`claude-agent-acp` notamment) et la règle avec `session/set_config_option`, sans changer la commande.

La liste proposée réunit `models` et les modèles annoncés par l’agent. Ces derniers sont découverts en ouvrant une session sans prompt (modes local et démo), puis mis en cache jusqu’à ce que la commande du profil change ; chaque exécution met aussi le cache à jour, ce qui est la seule découverte possible en mode Podman. Le bouton ⟳ du sélecteur redemande la liste.

Un modèle impossible à transmettre est refusé avant le lancement avec `model_unsupported` : pas de `model_arg` et un agent qui n’annonce pas d’option `model`, ou un modèle absent de la liste annoncée. Si l’agent n’a pas encore été découvert, le lancement le découvre d’abord (modes local et démo). En mode Podman, faute de découverte possible, la vérification a lieu au démarrage de la session et l’exécution échoue avec la même erreur. Les noms de modèles n’acceptent que lettres, chiffres et `. _ : / @ + -` (`invalid_model`).

Le modèle fait partie de l’accord : il est enregistré dans l’exécution (`model`), entre dans l’empreinte du profil vérifiée avant le lancement, et figure dans le journal (`model_selected`). Changer de modèle demande un nouveau lancement, une reprise ou une correction ; une exécution en file garde le sien.

Les settings et les prompts personnalisés des profils sont stockés localement dans SQLite. Les politiques et les prompts des sources sont définis dans `WORKFLOW.md`. Un workflow invalide expose une erreur et bloque le dispatch concerné sans arrêter les autres sources. Le rechargement est vérifié à chaque tick (0,5 s) et avant acceptation. Les changements de connexions via l’interface exigent l’arrêt des runs actifs.

### Démarrage automatique par tags

Dans **Configuration › Sources › Démarrage auto**, associer des tags libres aux profils déjà configurés. Une liste vide conserve le fonctionnement manuel. Les tickets déjà tagués et éligibles peuvent démarrer dès l’enregistrement.

```json
{
  "id": "mon-projet",
  "profile": "claude",
  "auto_launch_rules": [
    {"tag": "agent-ready", "profile": null},
    {"tag": "review-ai", "profile": "reviewer"}
  ]
}
```

`profile: null` choisit le profil de la source, avec son modèle par défaut et ses serveurs MCP. `auto_approve_labels` et l’option CLI `--auto-approve-label` restent acceptés : leurs tags utilisent ce profil par défaut. L’éditeur migre vers `auto_launch_rules` en vidant l’ancienne liste et sans dupliquer les tags. Les anciennes empreintes d’approbation restent reconnues.

- Correspondance exacte, insensible à la casse et aux espaces périphériques ; pas de virgule ni de joker, 100 caractères par tag, 20 règles au maximum. Plusieurs tags vers un même profil produisent une seule exécution. Des profils différents bloquent le lancement avec une erreur explicite. Un profil absent est une erreur de configuration.
- Le ticket doit être assigné au compte de la source, visible, éligible et sans conflit de routage. Une décision **Ignorer** est conservée. Les limites de concurrence et les priorités s’appliquent normalement.
- Sans plan, l’exécution est directe. Sinon, le dernier plan créé doit être validé et correspondre au titre et à la description actuels ; un brouillon, une génération en cours, un plan obsolète ou en échec bloque l’automatisation. Version et contenu sont vérifiés de nouveau au démarrage.
- Les tags ajoutés automatiquement par une source, ses colonnes GitLab actives, les labels du périmètre du board GitLab et `required_labels` ne peuvent pas servir de déclencheurs. Une configuration historique incompatible suspend son automatisation et affiche un avertissement, sans empêcher les actions manuelles.
- Les tags consommés sont enregistrés durablement dans la transaction SQLite qui met le run en file. Tant qu’un tag consommé est présent, aucun doublon n’est lancé, y compris après redémarrage. Retirer un déclencheur avant le démarrage rend l’accord caduc. Une annulation avant démarrage ne retire pas les tags.
- Après une fin définitive (succès, à revoir, échec, interruption), seuls les tags responsables sont retirés. Les retries internes les conservent. Au redémarrage, les runs interrompus ne sont pas relancés ; le retrait d’un run ayant démarré est réconcilié. Un échec du retrait conserve tous les résultats et ne réessaie que le retrait.
- Une absence confirmée des tags réarme le lancement : leur réajout volontaire permet un nouveau run avec une nouvelle branche, un nouveau worktree et une nouvelle session. Les résultats précédents restent disponibles.
- Les erreurs temporaires avant mise en file ont un délai exponentiel de 10 secondes à 5 minutes, au moins égal au délai demandé par le tracker. Les erreurs permanentes attendent un changement de contexte ou une action humaine. La raison et la prochaine tentative sont visibles ; les événements identiques sont dédupliqués. Un retrait refusé faute de permissions est réessayé toutes les 5 minutes.

En cas de refus Azure DevOps (HTTP 401 ou 403), vérifiez la validité du jeton, le droit `vso.work_write` et les permissions de modification du ticket. Si vous remplacez le jeton dans le coffre, l’application recharge la connexion au prochain passage. Le retrait reprend à l’échéance indiquée, sans relancer l’agent.

Le retrait demande les droits d’écriture : GitHub Issues, GitLab `api`, Azure DevOps Work items read and write. Les adaptateurs utilisent la [suppression individuelle GitHub](https://docs.github.com/en/rest/issues/labels#remove-a-label-from-an-issue), [`remove_labels` GitLab](https://docs.gitlab.com/api/issues/#update-an-issue) et un [PATCH Azure avec contrôle de révision](https://learn.microsoft.com/en-us/rest/api/azure/devops/wit/work-items/update?view=azure-devops-rest-7.1). Les autres tags sont préservés.

Chaque run conserve `profile_id`, `trigger`, `trigger_label` (compatibilité), `trigger_labels`, le modèle et la version du plan. Corrections, reprises internes, sélecteurs de modèles et diagnostics utilisent son profil effectif. Les événements `auto_approved`, `auto_approve_failed`, `auto_launch_tags_removed` et `auto_launch_tag_cleanup_failed` rendent le cycle observable. La configuration reste locale à SQLite. En mode local, les permissions ACP ponctuelles sont accordées automatiquement pour la tâche.

### Reprendre une session ACP externe

Dans les détails **Tickets** et **Exécutions**, **Reprendre la session ACP** liste les sessions historiques du ticket, avec date, agent, profil et résultat. La dernière disponible est sélectionnée. Une reprise externe ne crée aucun run Dark Factory et ne modifie aucun résultat.

- **Reprendre dans VS Code** ouvre le worktree de la session Claude dans une nouvelle fenêtre, via un workspace temporaire créé hors du dépôt. La tâche automatique lance `claude --resume <id>` dans le terminal intégré, ou `claude-agent-acp --cli --resume <id>` si la commande `claude` est absente. La commande s’exécute une seule fois par workspace. Pour réessayer, utilisez de nouveau le bouton. Si VS Code affiche une demande, la [confiance du workspace](https://code.visualstudio.com/docs/editing/workspaces/workspace-trust) et l’[autorisation des tâches automatiques](https://code.visualstudio.com/docs/debugtest/tasks#_control-automatic-task-execution) se gèrent dans l’éditeur.
- **Reprendre dans Zed** vérifie le worktree et retrouve l’identifiant exact avec `session/list`, puis ouvre ce worktree. Dans Zed, utiliser **Thread History → Import Threads**, choisir l’agent et la session indiquée. La sélection du fil reste manuelle ; aucun lien `zed://agent` ne cible une session existante. Voir la [documentation des agents externes Zed](https://zed.dev/docs/ai/external-agents).
- **Zed + terminal de reprise**, pour les profils `claude-agent-acp` et `claude`, ouvre le worktree dans Zed et lance la CLI avec `--resume <id>` dans un **terminal séparé**, sans import ni recherche manuelle. L’adaptateur installé est utilisé avec `--cli`, sinon la commande native `claude` prend le relais. Windows ouvre une console PowerShell ; macOS utilise Terminal ; Linux cherche `x-terminal-emulator`, GNOME Terminal, Konsole, Xfce Terminal ou xterm. Les applications nécessaires sont vérifiées avant d’ouvrir Zed. Si le lancement du terminal échoue ensuite, un message indique que Zed est déjà ouvert. Le terminal reste indépendant de Dark Factory. Le terminal intégré à Zed n’est pas pilotable depuis sa [CLI](https://zed.dev/docs/reference/cli).
- **Copier la commande Claude Code** prépare `claude-agent-acp --cli --resume <id>` lorsque cet adaptateur est installé, sinon `claude --resume <id>`. Le changement de dossier et les arguments sont échappés pour PowerShell sous Windows ou le shell sous Linux/macOS. Ni les secrets ni les arguments privés du profil ne sont copiés ; les secrets de profil nécessaires au modèle doivent être disponibles séparément dans le terminal choisi.
- **Copier l’identifiant ACP** reste possible pour le diagnostic. Les agents incompatibles, historiques introuvables, profils modifiés, worktrees supprimés et sessions encore actives sont signalés. Les environnements Podman et démo ne sont pas repris sur le poste. Une ancienne exécution n’est proposée que si son empreinte permet d’établir le profil compatible.

La reprise en terminal utilise un environnement système filtré, sans recopier les secrets ni les arguments privés du profil. La CLI utilise son authentification et sa configuration natives ; les éventuels secrets nécessaires au modèle doivent être configurés pour elle. Aucun prompt n’est envoyé automatiquement. L’ouverture du worktree et du terminal est sérialisée avec les reprises internes et le nettoyage du worktree ; une fois ouverte, la conversation externe reste sous la responsabilité de l’opérateur.

Les profils démarrant l’adaptateur avec `node <chemin>/@agentclientprotocol/claude-agent-acp/dist/index.js` sont également reconnus : la reprise conserve Node et le chemin du script, sans les autres arguments du profil. Les anciennes sessions ayant un identifiant ACP et un worktree local encore disponible sont proposées sans migration. La section **Reprendre la session ACP** se trouve sous le contenu des onglets du panneau de détails du ticket, dans **Mes tickets** ou **Exécutions**.

Le client de recherche initialise seulement l’agent et parcourt son historique, sans `session/new`, `session/load` ni prompt. Pour une ancienne empreinte devenue différente, le profil actuel de la source sert uniquement de candidat : l’identifiant exact et son dossier doivent être confirmés dans `session/list` avant toute reprise. Les sessions natives déjà créées restent sous la responsabilité de l’agent.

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

`handoff: tracker_state` poursuit la conversation jusqu’à perte d’éligibilité ou à la limite de tours, puis programme une continuation courte si nécessaire. Les adaptateurs ne changent jamais l’état d’un ticket : l’opérateur ou un outil externe doit le faire. Le mode desktop `local_review` est recommandé.

## Azure DevOps

`kind: azure_devops`. Clés requises de `provider` : `url` (URL d’organisation), `project`, `team`, `board_id`, `backlog_id`, `token_ref`. Option : `active_columns` (noms natifs de colonnes ; liste vide = toutes). Pour les tickets créés depuis l’interface : `work_item_type` (défaut : premier type du backlog), `area_path` (défaut : zone par défaut de l’équipe), `iteration_path` (défaut : celle choisie par Azure DevOps).

Token personnel de l’utilisateur, permission de lecture des work items/boards (`vso.work`) ; **lecture et écriture** (`vso.work_write`) pour créer des tickets. L’identité provient de `connectionData.authorizedUser`. Le périmètre combine les area paths d’équipe, les types du backlog et les colonnes du board. Les états sont ceux des work items, distincts des colonnes. Ils doivent être configurés pour le process utilisé.

Le backlog produit (`Microsoft.RequirementCategory`) inclut par défaut les tickets `Bug` même si [l’équipe Azure les suit séparément](https://learn.microsoft.com/en-us/azure/devops/organizations/settings/show-bugs-on-backlog?view=azure-devops). Les filtres de projet, de zone, d’état et de colonne continuent de s’appliquer. Si la description est vide, Dark Factory affiche les étapes de reproduction. Pour conserver strictement les types du backlog, définissez `tracker.provider.include_bugs: false` dans le workflow. Sur un autre backlog, `true` ajoute explicitement les bugs.

Lecture WIQL paginée par identifiant croissant, puis batches de 200 maximum. `id=ado:<hash-instance>:<work-item-id>`, identifiant humain qualifié et `native_ref` avec projet, work item et colonne. Les tags sont séparés par `;`, normalisés en minuscules ; la priorité native est conservée. Le lancement exige l’assignation à l’identité authentifiée et les colonnes configurées. Les relations de blocage complexes ne sont pas reconstruites : utiliser des labels/états d’éligibilité explicites.

Création : `POST {projet}/_apis/wit/workitems/${type}` en JSON-Patch, avec titre, zone, itération, tags et `System.AssignedTo` (nom unique du compte du token). La description Markdown est échappée en HTML, retours à la ligne compris ; elle n’est pas interprétée. Le work item démarre dans l’état initial du process : si celui-ci ne figure pas dans `active_states`, il faut le déplacer sur le board avant de le lancer. Le diagnostic valide une création avec `validateOnly=true`, sans rien enregistrer.

- [REST WIQL 7.1](https://learn.microsoft.com/en-us/rest/api/azure/devops/wit/wiql/query-by-wiql?view=azure-devops-rest-7.1)
- [Lecture par lots](https://learn.microsoft.com/en-us/rest/api/azure/devops/wit/work-items/get-work-items-batch?view=azure-devops-rest-7.1)
- [Périmètre d’équipe](https://learn.microsoft.com/en-us/rest/api/azure/devops/work/teamfieldvalues/get?view=azure-devops-rest-7.1)

## GitLab

`kind: gitlab`. Clés requises : `url`, `project` (path `groupe/projet` ou ID), `board_id`, `token_ref`. Option : `active_columns` (labels des colonnes ; liste vide = toutes).

Token personnel avec accès de lecture API/profil (`read_api`/`read_user` selon l’instance) ; scope `api` et au moins le rôle Planner sur le projet pour créer des tickets (sinon GitLab ignore labels et assignation). L’identité vient de `/api/v4/user`. États acceptés : `opened`, `closed`. Les labels des colonnes ne sont pas des états. Le scope du board conserve labels, milestone, assignee et poids ; les boards à filtre d’itération ou colonnes de statut ne sont pas pris en charge en V1 et sont refusés explicitement. Les boards de groupe ne sont pas pris en charge.

Pagination REST de 100 par page, échec atomique si une page échoue. `id=gl:<hash-instance>:<project-id>:<iid>` ; `native_ref` conserve projet/IID/board. Les assignations multiples sont acceptées si l’utilisateur courant en fait partie. La priorité est inconnue (`null`) ; les labels sont normalisés. Le flag de blocage fourni par l’API est respecté quand il existe.

Création : `POST /projects/:id/issues`, assignée à l’utilisateur du token, avec les labels saisis, ceux du filtre du board, le premier label de `active_columns` si aucun n’y figure, ainsi que la milestone et le poids du board : le ticket entre dans le périmètre du board et devient lançable. Le diagnostic lit les scopes du token (`/personal_access_tokens/self`) et le niveau d’accès au projet.

- [Boards API](https://docs.gitlab.com/api/boards/)
- [Issues API](https://docs.gitlab.com/api/issues/)
- [Scopes des tokens](https://docs.gitlab.com/security/tokens/access_token_scopes/)

## GitHub

`kind: github`. Clés requises de `provider` : `repository` (`propriétaire/nom`), `token_ref`. Options : `publish_token_ref` (secret utilisé pour pousser la branche et créer la PR ; défaut : `token_ref`), `url` (défaut `https://api.github.com` ; pour GitHub Enterprise Server, `https://<hôte>/api/v3`), `active_labels` (labels rendant un ticket lançable ; liste vide = tous). Recommandé : un label dédié, par exemple `dark-factory`, pour ne confier à l’agent que les issues choisies explicitement.

Source : les issues d’un dépôt, sans board GitHub Projects en V1. Les pull requests renvoyées par l’API issues sont ignorées. États acceptés : `open`, `closed`.

Token *fine-grained* limité au dépôt, permission **Issues : lecture**, ou **lecture et écriture** pour créer des tickets, se les attribuer ou publier un plan (les métadonnées sont incluses). Pour publier les PR depuis l’application, accordez **Contents** et **Pull requests** en lecture et écriture. Un token *classic* doit avoir `repo` pour un dépôt privé. Le compte doit avoir au moins le rôle Write pour que GitHub accepte les labels et l’assignation d’une nouvelle issue. L’identité provient de `/user`.

Pagination de 100 par page via l’en-tête `Link`, limitée à l’hôte configuré ; échec atomique si une page échoue. `id=gh:<hash-instance>:<repository-id>:<numéro>` ; `native_ref` conserve dépôt, identifiant du dépôt et numéro. Le lancement exige que l’utilisateur authentifié fasse partie des assignés. La relecture par ID interroge chaque issue : une issue supprimée ou transférée (404, 410, 301) est traitée comme disparue. Un `403` avec `x-ratelimit-remaining: 0` est un dépassement de quota, réessayé après `x-ratelimit-reset`.

Création : `POST /repos/{o}/{r}/issues`, assignée à l’utilisateur du token ; le premier label de `active_labels` est ajouté si aucun label saisi n’en fait partie, pour que le ticket soit lançable. Le diagnostic envoie une création sans titre, que GitHub refuse après le contrôle des droits : un `422` prouve l’accès en écriture sans rien créer.

- [Issues API](https://docs.github.com/en/rest/issues/issues)
- [Pagination](https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api)
- [Limites de débit](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)

## Microsoft 365 : Excel et listes SharePoint

`kind: m365_excel` (les lignes d’un tableau Excel) ou `kind: m365_list` (les éléments d’une liste SharePoint), lus via Microsoft Graph (`src/dark_factory/microsoft.py`).

**Connexion avec le compte de l’utilisateur.** Dark Factory agit avec les droits de la personne connectée (permissions déléguées), par le flux *device code* : un code à saisir sur `https://microsoft.com/devicelogin`. Prérequis, une fois par organisation : une application Entra ID (Inscriptions d’applications) avec **Autoriser les flux de clients publics** activé et les permissions déléguées `User.Read`, `Sites.ReadWrite.All` et `offline_access`. Selon la politique du tenant, un administrateur doit donner son consentement.

- Interface : Configuration › Sources › Ajouter, type « Excel (Microsoft 365) » ou « Liste SharePoint », puis **Se connecter à Microsoft 365**. Le serveur garde le *device code* ; la page ne reçoit que le code à saisir.
- CLI : `dark-factory m365-login --client-id <GUID> --tenant contoso.com --secret m365-backlog`.

Le coffre ne contient que le *refresh token*, sous le nom du secret de la source. L’adaptateur l’échange contre des jetons d’accès d’une heure et enregistre le nouveau *refresh token* que Microsoft renvoie. Une connexion révoquée ou expirée (`invalid_grant`) donne `tracker_auth_error` : il faut se reconnecter depuis le formulaire ou avec la commande.

Clés de `provider` communes : `client_id` (requis), `tenant` (ID ou domaine ; défaut `organizations`), `token_ref`, `active_labels` (tags rendant un ticket lançable ; vide = tous), et les colonnes, désignées par leur nom affiché :

| Clé | Défaut | Rôle |
|---|---|---|
| `title_column` | `Title` | Titre du ticket, requis |
| `state_column` | `Status` | État ; comparé à `active_states` et `terminal_states`, sans casse |
| `description_column` | `Description` | Optionnelle. Le texte enrichi (HTML) est réduit à son texte |
| `labels_column` | — | Optionnelle. Valeurs séparées par `,` ou `;`, ou colonne à choix multiple |
| `assignee_column` | — | Optionnelle. Vide : tous les tickets sont ceux de l’utilisateur |

Une colonne requise ou nommée explicitement mais absente donne `tracker_config_error`. Les états sont libres : `active_states` et `terminal_states` sont obligatoires, comme pour Azure DevOps.

**Excel** (`m365_excel`). `file` : le lien du fichier (Partager › Copier le lien, résolu par `/shares`), ou son chemin dans la bibliothèque du site `site`, ou dans le OneDrive de l’utilisateur sans `site`. `table` : le nom du tableau Excel (une plage simple ne suffit pas). `id_column` (défaut `ID`) : un identifiant unique par ligne, rempli par l’équipe, car Excel ne donne pas d’identité stable à une ligne. Une ligne sans ID est ignorée ; un ID présent sur plusieurs lignes est ignoré sur toutes. Le tableau est lu en une requête (`/range`). Une écriture retrouve d’abord la ligne par son ID, puis ne réécrit que les cellules modifiées. `id=xl:<hash-instance>:<ID>`. La colonne responsable contient un e-mail ou un nom, comparé à ceux du compte. Création : nouvelle ligne avec l’ID numérique suivant, le premier état actif, l’e-mail de l’utilisateur.

**Liste SharePoint** (`m365_list`). `list` : l’adresse de la liste (le site en est déduit), ou son nom (affiché ou d’URL) avec `site`. Les noms affichés des colonnes sont traduits en noms internes (`/columns`). `Title` désigne toujours la colonne titre, quelle que soit la langue du site. `id=spl:<hash-instance>:<ID élément>`. Les états sont filtrés par Dark Factory : un filtre côté SharePoint exigerait une colonne indexée. Une colonne **Personne** est comparée à l’identifiant de l’utilisateur dans la liste des utilisateurs du site ; sinon, la colonne texte est comparée à son e-mail ou à son nom. « M’attribuer », la création et le retrait des tags de démarrage écrivent dans les champs de l’élément.

Limites : pas de commentaires (la publication d’un plan sur le ticket n’est pas proposée), pas de diagnostic d’écriture, pas de priorité. Graph applique ses limites de débit (`429` et `Retry-After`).

- [Flux device code](https://learn.microsoft.com/entra/identity-platform/v2-oauth2-device-code)
- [Tableaux Excel dans Graph](https://learn.microsoft.com/graph/api/resources/table)
- [Éléments de liste](https://learn.microsoft.com/graph/api/resources/listitem)
- [Accès par lien de partage](https://learn.microsoft.com/graph/api/shares-get)

### Excel en fichier local (OneDrive), sans application

`kind: excel_file`. Cette source lit un classeur présent sur le poste, en général un fichier SharePoint synchronisé par OneDrive (« Synchroniser » ou « Ajouter un raccourci à Mon OneDrive »). Elle ne demande **ni application Entra ID ni secret** : OneDrive tient la copie locale à jour, dans les deux sens, et Dark Factory la relit à chaque lecture des tickets. Seuls les changements du fichier provoquent une nouvelle analyse, détectés par sa date de modification et sa taille.

Elle est **en lecture seule**. Dark Factory n’écrit jamais dans le fichier, il n’y a donc pas de conflit possible avec l’équipe. En contrepartie, « M’attribuer », la création de tickets et le retrait des tags de démarrage ne sont pas proposés : ces changements se font dans Excel.

Clés de `provider` :

- `path` (requis) : chemin absolu du `.xlsx` ou `.xlsm`. Sous Windows, clic droit › « Copier en tant que chemin d’accès » ; les guillemets ajoutés sont retirés par le formulaire.
- `table` : nom d’un tableau Excel, sinon d’une feuille. Vide : le seul tableau du classeur s’il n’y en a qu’un, sinon la première feuille, avec l’en-tête en première ligne.
- `header_row` : numéro, dans Excel, de la ligne qui contient les noms de colonnes, quand la feuille commence par un titre ou des notes. Vide : la ligne 1. Ignoré pour un tableau Excel, qui a son propre en-tête. Dans le formulaire, « Ligne des en-têtes » la propose parmi les 20 premières.
- `id_column` (défaut `ID`) et les colonnes `title_column`, `state_column`, `description_column`, `labels_column`, `assignee_column`, comme pour Excel Microsoft 365.
- `me` : avec une colonne responsable, votre nom ou e-mail tel qu’il est écrit dans le fichier (plusieurs, séparés par des virgules). Requis dans ce cas.

Les valeurs lues sont celles qu’Excel a calculées et enregistrées, pas les formules. `id=xlf:<hash-instance>:<ID>`. Un fichier absent (OneDrive arrêté ou déconnecté) ou illisible pendant sa mise à jour donne une erreur réessayable : `source_file_missing` ou `source_file_unreadable`. Le nom du board affiche la date de dernière modification du fichier, pour repérer une copie qui ne se met plus à jour. Conseil : clic droit › « Toujours conserver sur cet appareil », pour que OneDrive garde le fichier sur le disque.

#### Aperçu et aide à la configuration

Dès qu’un chemin valide est saisi, le formulaire ouvre le fichier en lecture (`POST /api/v1/sources/excel/preview`) et affiche :

- les tableaux et les feuilles du classeur, pour choisir la zone ;
- l’en-tête et les 8 premières lignes, avec pour chaque colonne un menu de rôle (ID, Titre, Statut, Description, Tags, Responsable) ;
- les valeurs de la colonne statut sous forme de pastilles. Chaque clic fait passer une valeur d’ignorée à active, puis à terminale.

Des règles proposent les rôles à partir des noms de colonnes (`N°`, `Intitulé`, `État`…) puis, à défaut, à partir des valeurs : entiers uniques pour l’ID, peu de valeurs dont une terminée pour le statut. Les valeurs ressemblant à « terminé », « fait », « clos » ou « abandonné » sont proposées comme états terminaux. Une recommandation signale ce qui manque ou pose problème : pas d’ID, IDs vides ou en double, pas de titre, pas de statut, et en option une colonne de tags. Sous les boutons, le formulaire liste aussi les informations encore manquantes, pour tous les types de source.

**Demander à l’agent** (`POST /api/v1/sources/excel/agent`) : l’agent choisi pour la source reçoit l’en-tête et 10 lignes, sans aucun outil (chaque demande de permission est refusée), et répond en JSON. Il propose un rôle par colonne, les états actifs et terminaux, les colonnes à créer et des conseils. Seuls les noms de colonnes réellement présents dans l’en-tête sont retenus. « Appliquer les suggestions » les reporte dans le formulaire. Cette demande n’est disponible qu’en mode local (ou démo), et l’échantillon part chez le fournisseur du modèle.

**Ajouter au fichier** (`POST /api/v1/sources/excel/columns`) : seule écriture faite par Dark Factory, toujours après confirmation. Elle ajoute une colonne `ID` (numérotée à partir de 1), `Statut` (à « À faire ») ou `Tags` (vide), à droite des données, pour les lignes non vides, et étend le tableau Excel s’il y en a un. L’écriture est refusée :

- si le fichier est ouvert dans Excel sur ce poste (fichier verrou `~$…`) ;
- si la colonne existe déjà, ou si la colonne à droite des données n’est pas vide ;
- si le fichier a changé depuis sa lecture.

Une copie est gardée avant l’écriture, dans `<data-dir>/excel-backups/`, hors du dossier synchronisé. OneDrive envoie ensuite la modification à SharePoint. Attention : la bibliothèque utilisée (`openpyxl`) peut ne pas conserver les graphiques et les images du classeur.

### Donner aux agents l’accès à Excel, SharePoint et OneDrive

C’est distinct de la source de tickets : il s’agit de laisser l’agent lire un document pendant son travail. On déclare pour cela un serveur MCP Microsoft 365 dans le profil (voir « Serveurs MCP des agents »). Par exemple [`@softeria/ms-365-mcp-server`](https://github.com/softeria/ms-365-mcp-server), en stdio, avec `--org-mode` pour SharePoint :

```json
{"name": "ms365", "command": "npx", "args": ["-y", "@softeria/ms-365-mcp-server", "--org-mode"]}
```

Ce serveur gère sa propre connexion et ne réutilise pas le jeton de la source. Il faut se connecter une fois sur le poste avec `npx @softeria/ms-365-mcp-server --login` : son jeton est mis en cache dans le coffre du système. Il fonctionne donc en mode local. En Podman, il faut l’installer dans l’image et lui fournir un jeton. Les sessions de planification refusent les outils d’écriture.

## Erreurs et secrets

Les adaptateurs exposent des erreurs `FactoryError` avec `code`, `message`, `retryable` et éventuellement `retry_after`. Catégories : configuration, authentification, HTTP, transport, payload, pagination, rate limit. `429` respecte `Retry-After`, plafonné à une heure. Un échec de réconciliation conserve les workers actifs ; un fetch candidat en échec ne lance rien.

Un record mal formé est omis et journalisé lors de la découverte, mais fait échouer la lecture par IDs : l’orchestrateur ne doit pas confondre malformation et disparition. Une requête avec une liste d’états/IDs vide ne fait aucun appel réseau.

Références : `$ENV_NAME` ou `keyring:nom`. Les valeurs littérales sont refusées. HTTPS est obligatoire, sauf `provider.allow_http: true` explicite pour un environnement de test. Les redirections HTTP ne sont pas suivies pour ne pas déplacer les credentials vers un autre hôte.

## API locale

Toutes les routes `/api/v1` nécessitent le cookie de session ou `Authorization: Bearer <jeton local>`.

- `GET /state`, `/issues`, `/issues/{id}`, `/runs`, `/runs/{id}`, `/settings`.
- `GET /issues/{id}/sessions` : sessions ACP historiques (dernière d’abord), cibles compatibles et motif d’indisponibilité.
- `POST /runs/{id}/resume-session` : `{target: "zed" | "zed_terminal" | "claude_code" | "acp_id"}` ; identifiant exact, métadonnées et instructions ou commande prête à copier. `zed_terminal` ouvre Zed et un terminal de reprise Claude séparé. Les contrôles de propriété du worktree sont ceux d’`open-worktree`.
- `GET /state` fournit le chemin du dépôt local dans `sources[].repository`, les règles effectives dans `auto_launch_rules`, les anciens `auto_approve_labels`, les tags interdits dans `forbidden_auto_launch_tags` et l’éventuelle `automation_error`. Le champ `remote` identifie le projet ou board distant. Les tickets peuvent appartenir à plusieurs sources (`source_ids`).
- `PATCH /layout` enregistre localement les préférences d’affichage dans SQLite, indépendamment des paramètres des agents. Chaque champ est facultatif. `theme` accepte `system` (par défaut), `light` ou `dark`. `sidebar_closed` masque le menu et `tickets`, `plans`, `executions` indiquent la largeur de la liste en pourcentage (25 à 70). `GET /state` renvoie les valeurs enregistrées dans `layout`.
- `POST /issues/{id}/decision` : `{action, message?, model?, plan_id?}` ; actions `approve`, `ignore`, `cancel`, `resume`, `correct`, `review`. `model` vide : modèle par défaut (voir « Choix du modèle »). `plan_id` (avec `approve`) lance l’implémentation avec ce plan, qui doit être validé et appartenir au ticket.
- Plans : `GET /plans` (filtre `?issue_id=`), `GET /plans/{id}` ; `POST /issues/{id}/plans` `{model?}` génère un nouveau plan (sans `model` : `default_model` du profil) ; `PUT /plans/{id}` `{content}` enregistre une version écrite à la main ; `POST /plans/{id}/revise` `{comment, model?}` demande une nouvelle version à l’agent (sans `model` : celui de la génération précédente) ; `POST /plans/{id}/validate` valide la dernière version d’un brouillon ; `POST /plans/{id}/publish` publie le plan en commentaire sur le ticket (la version validée, sinon la dernière) et l’enregistre dans `published` (`version`, `validated`, `url`, `published_at`) ; `POST /plans/{id}/cancel` arrête une génération. La publication demande le droit d’écrire sur le tracker (GitHub : Issues read and write ; GitLab : scope `api` ; Azure DevOps : Work items read and write) ; un refus renvoie `tracker_write_denied`, `comment_error` ou, pour une source sans commentaires, `comment_unsupported`. Le modèle de chaque génération est vérifié comme au lancement (`invalid_model`, `model_unsupported`). Statuts : `generating`, `draft`, `validated`, `obsolete`, `failed`. Une génération occupe une place d’agent (`max_concurrent_agents`) : sans place libre, l’erreur `agents_busy` est renvoyée.
- `GET /profiles/{id}/models` et `GET /sources/{id}/models` (profil de la source), `?refresh=true` pour redemander à l’agent : `models` (`id`, `name`, `declared`, `announced`), `default_model`, `agent_default`, `selection` (`argument`, `acp`, `none` ou `unknown` tant que l’agent n’a pas été découvert), `discovered_at`, `error`.
- `POST /refresh` : déclencheur asynchrone coalescé ; `GET /events` : SSE avec reprise par `Last-Event-ID`.
- `GET /runs/{id}/worktree-status` indique si le diff est obsolète (`stale`) sans modifier les exports.
- `POST /runs/{id}/refresh-worktree` actualise les exports de la dernière exécution locale terminée du ticket. La réponse indique si le contenu ou le commit a changé (`changed`).
- `GET /runs/{id}/diff`, `/runs/{id}/artifacts/{filename}` : diff et exports limités aux noms connus.
- `PUT /settings`, `POST /secrets` (écriture seule), `POST /doctor`.
- `POST /runs/{id}/pull-request` : publie le dernier run d’un ticket GitHub en attente de revue ou validé, en mode local : commit des changements restants, push de la branche de tâche avec le secret de publication (en-tête HTTP passé par l’environnement, aides d’identification de l’utilisateur désactivées, hooks désactivés), puis création ou reprise de la PR. Renvoie le run avec `pull_request` (`url`, `number`, `branch`, `base`, `head_sha`, `published_at`).
- `GET /secrets` : noms des secrets enregistrés par l’application ou référencés par une source, présence dans le coffre et sources qui les utilisent ; `GET /secrets/{nom}` : présence d’un nom. Aucune valeur n’est renvoyée.
- `POST /sources/check` et `POST /sources` : ajout guidé d’une source (`id`, `kind`, `repository` local, `base_ref`, `agent`, `token_name`, `token?`, `provider`, `active_states`, `terminal_states`, `active_filter`, `auto_approve_labels?`). La vérification utilise le token saisi sans l’enregistrer. La création vérifie le dépôt local et la branche de base, enregistre le token, écrit `<data-dir>/workflows/<id>.md`, puis enregistre la source. Le champ `agent` accepte les identifiants de `profiles[]` (par exemple `codex`) et les trois profils intégrés. Un profil existant est toujours réutilisé. Seuls les profils intégrés manquants sont créés automatiquement. Les états sont déduits pour GitHub et GitLab, à fournir pour Azure DevOps.
- `POST /sources/{id}/issues` : crée un ticket sur le tracker de la source (`title`, `description` Markdown, `labels`, `launch`), assigné à l’utilisateur du token, puis l’observe aussitôt et relance l’actualisation de la source. Avec `launch: true` et un ticket éligible, il est accepté et lancé comme avec `approve`. Même avec `launch: false`, si le ticket éligible porte un tag configuré dans `auto_approve_labels` de la source, il est mis en file automatiquement (`trigger: "auto"`). Réponse : `{ticket, run, warning}` ; `warning` explique pourquoi un ticket créé n’est pas encore lançable (assignation ignorée, label ou colonne inactifs, état). `GET /state` indique pour chaque source `can_create`. Refus du fournisseur : `tracker_write_denied` (droits du token) ou `issue_create_error`.
- `GET /board/others` renvoie les tickets actifs des sources du dernier cycle réussi qui ne sont pas assignés au compte de la source. Ces aperçus restent en mémoire, hors de la file personnelle et du serveur MCP. `assignment` vaut `unassigned` pour un ticket libre ou `other` pour un ticket déjà attribué.
- `POST /sources/{source_id}/issues/{issue_id}/assign` relit un ticket libre avant de l’attribuer au compte du token. L’application attend la confirmation du tracker et n’exécute aucun agent. GitHub utilise [l’ajout d’un responsable](https://docs.github.com/en/rest/issues/assignees#add-assignees-to-an-issue) avec Issues en écriture. Azure DevOps [vérifie la révision](https://learn.microsoft.com/en-us/rest/api/azure/devops/wit/work-items/update?view=azure-devops-rest-7.1) avec Work items en écriture. GitLab utilise [la mutation GraphQL `issueSetAssignees`](https://docs.gitlab.com/api/graphql/reference/mutations/#issuesetassignees) en mode `APPEND` pour préserver les assignations concurrentes. Le scope `api` et le droit d’assignation sont nécessaires.
- `POST /doctor` ajoute, pour chaque source, une vérification non bloquante « ticket creation » : le token peut-il créer des tickets, et le compte assigner et étiqueter.
- `GET /connections/{source-id}/boards` : identité et découverte des boards.
- `GET /{issue_identifier}` : alias de lecture recommandé par la spec, après les routes réservées.

Les erreurs métier utilisent `{error:{code,message,retryable}}`. Les erreurs de validation de schéma FastAPI utilisent HTTP 422. Aucun serveur distant multi-utilisateur n’est fourni.

`GET /state` expose `execution_mode`. Les nouvelles exécutions exposent aussi ce champ ; leur `workspace` comporte `branch` et `repository` pour le mode local. Après nettoyage, `workspace` devient `null`, `workspace_removed` vaut `true` et la branche reste consultable dans les artefacts. Aucun changement de route n’est nécessaire.
