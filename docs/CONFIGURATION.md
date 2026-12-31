# Configuration et workflows

[Accueil](../README.md) · [Documentation](README.md) · Configurer un projet

Dans **Configuration**, commencez par [ajouter une source](SOURCES.md). Pour personnaliser le comportement, repérez d’abord où se trouve le réglage.

| Emplacement | Que régler ? |
| --- | --- |
| [Paramètres JSON](../examples/settings.json) | Dépôt, mode, concurrence, [profils et modèles](AGENTS-ACP.md), [MCP](MCP.md) et [tags](AUTOMATISATION.md) |
| [Workflows hybrides](#workflows-hybrides) | Enchaînement de profils ACP, fonctions Python et commandes |
| [Configuration de la source](#configuration-de-la-source) | États et filtres, prompt, hooks et validations |
| [Coffre système](#données-et-secrets) | Valeurs des jetons et clés du modèle |

Pour les intégrations, consultez l’[API locale](API.md) et les [options Microsoft 365](MICROSOFT.md).

## Application

L’éditeur Configuration utilise le schéma `Settings` :

- `execution_mode` : `local` (défaut, y compris si absent dans une ancienne configuration) ou `podman`. Le sélecteur visuel et l’éditeur JSON modifient le même champ. Enregistrer avant le diagnostic.
- `sources[]` : `id` unique, `source_config` chemin absolu du fichier Markdown, `repository` chemin du dépôt, `base_ref` (défaut `HEAD`), `profile` (défaut `dcode`), `default_workflow` (identifiant YAML facultatif), `auto_launch_rules` (règles de démarrage par tag, défaut `[]`), `auto_approve_labels` (ancien format toujours accepté). Voir [Démarrage automatique par tags](AUTOMATISATION.md).
- `profiles[]` : `id` unique, `image`, `command` tableau d’arguments sans shell, `secret_env` mapping variable du modèle → référence de secret, `memory_mb` (4096), `cpus` (2), `pids` (512), `mcp_servers`, `models` (modèles proposés dans l’interface), `default_model` (modèle utilisé quand aucun n’est choisi au lancement), `model_arg` (arguments qui choisissent le modèle, par exemple `["--model", "{model}"]`).
- `max_concurrent_agents` : plafond global, défaut 2.
- `distribution` : nom de la distribution WSL, défaut `DarkFactory`.

En mode local, `command` désigne un exécutable installé sur le poste ; `image`, `memory_mb`, `cpus`, `pids` et `distribution` ne sont utilisés que par Podman. Le diagnostic local vérifie Git, les commandes des profils, les dépôts et Bash si un workflow utilise des hooks. Il ne lance jamais WSL/Podman. Les commandes reçoivent un environnement filtré, les chemins de configuration utilisateur et les secrets explicitement attachés au profil.

Les settings et les prompts personnalisés des profils sont stockés localement dans SQLite. Les politiques et les prompts des sources sont définis dans `WORKFLOW.md`. Un workflow invalide expose une erreur et bloque le dispatch concerné sans arrêter les autres sources. Le rechargement est vérifié à chaque tick (0,5 s) et avant acceptation. Les changements de connexions via l’interface exigent l’arrêt des runs actifs.

## Configuration de la source

Le front matter est un mapping YAML suivi d’un prompt Liquid strict (`issue` et `attempt`). Une variable ou un filtre inconnu fait échouer la tentative. `plan` contient le plan validé avec lequel l’exécution a été lancée, et vaut `nil` sans plan : `{% if plan %}…{% endif %}` fonctionne. Si le prompt n’utilise pas `plan`, le plan validé est ajouté à la fin du premier tour. Les sections prises en charge :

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

### Charger un fichier de configuration explicite

```powershell
uv run dark-factory doctor
uv run dark-factory desktop
# Ou un fichier de configuration associé à un dépôt existant :
uv run dark-factory serve C:/projects/app/WORKFLOW.md --repository C:/projects/app --open
```

## Workflows hybrides

Dans **Configuration → Workflows**, collez [l’exemple complet](../examples/full-development.yaml). Adaptez les identifiants de profil à votre installation et définissez les commandes de test dans `validation` du `WORKFLOW.md` de la source. Pour enregistrer plusieurs graphes, séparez les documents YAML par une ligne `---`. L’application conserve le texte dans `Settings.workflows_yaml`.

Dans **Configuration → Sources → Lancement par défaut**, sélectionnez le workflow enregistré. Ce choix s’applique aux nouveaux lancements et aux règles de tag sans cible. Sur un ticket, vous pouvez choisir un autre workflow ou revenir au profil ACP de la source. Une règle de tag explicite, par exemple `workflow:full-development`, reste prioritaire. Une reprise conserve le choix initial.

Le champ `default_workflow` de la source contient l’identifiant YAML, par exemple `full-development`. Le champ `source_config` pointe vers le fichier Markdown qui configure le tracker et les commandes de validation. Une étape YAML `run_tests` exécute les commandes de la section `validation` de ce fichier. Les anciennes configurations contenant `workflow` sont lues automatiquement et le prochain enregistrement écrit `source_config` sans déplacer le fichier. Sur `POST /api/v1/issues/{issue_id}/decision`, `{"action":"approve"}` hérite du choix de la source. Ajoutez `"workflow_id":"full-development"` pour choisir un workflow ou `"workflow_id":""` pour lancer directement l’agent.

Les étapes s’exécutent en série dans un même worktree. `depends_on` rend accessibles les résultats et statuts des prédécesseurs directs et transitifs via `results` et `steps`. Le contexte comprend aussi `ticket` (alias `issue`), `workspace` et `attempt`. Une condition `when` exige un booléen. Une étape ignorée fournit la valeur `null`. Utilisez `{{ results.tests | json }}` pour transmettre une structure à un agent.

- **ACP**. Chaque étape ouvre une session du profil indiqué, avec son modèle par défaut, ses secrets et ses serveurs MCP. Son `prompt` Liquid définit le tour. Avec `outputs`, la réponse doit être un objet JSON contenant exactement les champs demandés. Les types disponibles sont `string`, `boolean`, `integer`, `number`, `object` et `list[…]`.
- **Python**. Le registre intégré accepte `run_tests` et `get_git_diff`. La première fonction exécute les validations de la source et renvoie `passed` et `checks`. Un test négatif donne `passed: false`. Si ces validations ont déjà été exécutées, la fabrique évite de les répéter en fin de run. La seconde fonction retourne le diff des fichiers suivis depuis la révision initiale, sous la clé `output`.
- **Commande**. Le backend exécute le tableau d’arguments tel quel. Le résultat contient `command`, `exit_code`, `output` (64 Kio maximum) et `truncated`. Un code non nul fait échouer l’étape. Les commandes et les hooks du graphe utilisent l’environnement de base de la source sans les secrets des profils ACP. Sous Podman, le conteneur change pour chaque session. En mode local, vérifiez les commandes avant d’activer un tag, car elles tournent sur votre poste.

Une erreur technique arrête le graphe et bloque les étapes restantes. Dans **Exécutions**, ouvrez une étape dans l’activité ou le résultat pour lire ses entrées, sa réponse brute, son résultat validé et son journal. L’API les fournit dans `steps` sur `GET /api/v1/runs/{run_id}`. Le sélecteur de reprise externe distingue les sessions par étape. Une reprise ou une correction dans Dark Factory réexécute le graphe depuis le début sur le worktree conservé.

### Skills locaux pour ACP

Dans Configuration → Agents, ajoutez un identifiant et un chemin absolu vers un dossier de confiance contenant SKILL.md. Cochez les références permanentes sur le profil. Dans les réglages JSON, le catalogue est `"skills": {"spec-plan": "/opt/skills/spec-plan"}` et le profil porte `"skills": ["spec-plan"]`. Les listes sont vides par défaut. Les dossiers sont copiés avec leurs ressources, sans liens symboliques. Le contenu sélectionné fait partie de l’acceptation du ticket.

L’exemple [skills.yaml](../examples/skills.yaml) ajoute une référence pour un seul nœud. Le profil passe en premier, sans doublons. Chaque session reçoit un dossier temporaire hors worktree, monté en lecture seule sous Podman. Utilisez codex-acp (.agents/skills) ou claude-agent-acp (.claude/skills) annonçant sessionCapabilities.additionalDirectories. La capacité autorise l’accès mais ne certifie pas la découverte. Demandez explicitement le skill dans le prompt et vérifiez sa prise en compte avec votre version. Dcode et les adaptateurs inconnus sont refusés avec des skills.

### Documents d’étape

Voir [documents.yaml](../examples/documents.yaml). Déclarez `artifacts` sur un nœud ACP, Python ou commande. Chaque élément contient un `path` relatif au worktree, un `label` facultatif et, pour un dossier, un `entrypoint` relatif à celui-ci. La copie a lieu après validation de la sortie et avant le nœud suivant. Une pièce indisponible est signalée séparément. Limites par étape de 10 pièces, chacune de 200 fichiers et 10 Mio au maximum. Les liens, chemins cachés, fichiers spéciaux et noms sensibles sont refusés. Les valeurs des secrets résolus pour les agents de cette exécution sont filtrées. Ne joignez jamais de données confidentielles, le filtre ne peut pas reconnaître tous les secrets.

Dans Tickets ou Exécutions, ouvrez Activité ou Résultat. Les documents persistent dans le répertoire de données `documents/` après suppression du worktree et actualisation du patch. L’API authentifiée `GET /api/v1/runs/{run_id}/documents/{id}` vérifie le manifeste de l’étape et l’empreinte. Avec `?download=true`, elle renvoie le fichier original ou une archive ZIP. N’ouvrez les originaux hors du lecteur que si vous leur faites confiance.

Le lecteur HTML statique regroupe les pages dans un cadre sandboxé. Liens relatifs, ancres, styles locaux et images PNG/JPEG sont pris en charge. La mise en page peut différer, les styles sont partagés entre pages. Les scripts, formulaires, ressources réseau et liens nécessitant un serveur sont désactivés.

### Validation humaine d’une étape

[approval.yaml](../examples/approval.yaml) combine les trois fonctions. Configurez le profil codex et le skill spec-plan ou adaptez l’exemple. Une étape `approval` exige un titre et un prompt Markdown rendu par Liquid. `depends_on` et `when` suivent les mêmes règles que les autres étapes. `artifacts_from` ne peut citer que des ancêtres. Vous pouvez ajouter plusieurs validations successives.

Accepter le ticket lance le travail. Chaque validation suspend ensuite le workflow et libère la place de l’agent. Rouvrez Tickets ou Exécutions pour répondre tant que le serveur fonctionne. L’accord rend disponible `{{ results.accord.decision }}` (approve), `comment` et `at` (date UTC). Un refus exige un commentaire et arrête le run. Annuler l’interrompt. Aucune de ces deux actions ne publie le résultat ni ne relance le workflow.

Pendant l’attente, laissez le worktree intact, y compris les fichiers ignorés par Git. Une modification invalide l’accord. Après arrêt du serveur, l’historique reste consultable et la relance manuelle recommence à la première étape, dans le worktree conservé si disponible. Il n’y a pas de reprise du graphe.

## Plans historiques

Les lancements explicites ignorent les anciennes versions. Relancez les demandes liées à un ancien plan après vérification des instructions. Retirez les références Liquid à la variable globale `plan` des modèles de source et de profil. Aucune configuration existante ne sera réécrite.

Sur un ticket ayant un historique de plans, une règle automatique doit cibler un workflow dont chaque étape initiale est un `approval` inconditionnel. Ajoutez cet accord en tête, puis faites dépendre les premières étapes de cet accord. Sinon, lancez manuellement. Sans historique, les profils et workflows directs restent disponibles.

Les exemples [direct](../examples/direct.yaml) et [avec accord](../examples/plan-review.yaml) utilisent le profil `dcode` par défaut. Configurez son adaptateur ACP pour produire du JSON structuré ou remplacez cet identifiant par un profil compatible. Le nœud ACP nommé plan transmet `{{ results.plan.actions }}`. Pour ajouter des tests avant la revue, insérez sous steps le fragment suivant et remplacez la dépendance de review par [tests].

```yaml
  tests:
    type: python
    function: run_tests
    depends_on: [implement]
```

Configurez les validations de la source. Vérifiez explicitement `results.tests.passed` avant livraison.

## Données et secrets

Les données réelles sont dans le répertoire utilisateur `DarkFactory` retourné par `platformdirs` ; la démo utilise `DarkFactory-Demo`. `--data-dir` permet de choisir un répertoire. Chaque répertoire est protégé par un verrou d’instance et possède un espace runtime distinct.

| Donnée | Emplacement |
|---|---|
| Tokens | Coffre système : Trousseau macOS, Gestionnaire d’identification Windows, Secret Service Linux ; service `dark-factory` |
| Sources, profils, tickets, résultats, noms des secrets | `factory.sqlite` dans le dossier de données (`~/Library/Application Support/DarkFactory` sous macOS) |
| Configurations de source générées | `workflows/<source>.md` dans ce même dossier |

Les valeurs des tokens ne sont jamais réaffichées ; **Coffre de secrets** liste leurs noms et les sources qui les utilisent. Un secret enregistré par une version antérieure n’apparaît qu’une fois utilisé par une source, le coffre ne permettant pas de lister ses entrées. Pour supprimer un token de la machine (macOS) : `security delete-generic-password -s dark-factory -a <nom>`, et le révoquer aussi côté GitHub, GitLab ou Azure DevOps.

## Erreurs et secrets

Les adaptateurs exposent des erreurs `FactoryError` avec `code`, `message`, `retryable` et éventuellement `retry_after`. Catégories : configuration, authentification, HTTP, transport, payload, pagination, rate limit. `429` respecte `Retry-After`, plafonné à une heure. Un échec de réconciliation conserve les workers actifs ; un fetch candidat en échec ne lance rien.

Un record mal formé est omis et journalisé lors de la découverte, mais fait échouer la lecture par IDs : l’orchestrateur ne doit pas confondre malformation et disparition. Une requête avec une liste d’états/IDs vide ne fait aucun appel réseau.

Références : `$ENV_NAME` ou `keyring:nom`. Les valeurs littérales sont refusées. HTTPS est obligatoire, sauf `provider.allow_http: true` explicite pour un environnement de test. Les redirections HTTP ne sont pas suivies pour ne pas déplacer les credentials vers un autre hôte.

---

[Sommaire](README.md) · [Connecter une source](SOURCES.md)
