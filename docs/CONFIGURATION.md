# Configuration et workflows

[Accueil](../README.md) · [Documentation](README.md) · Configurer un projet

Dans **Configuration**, commencez par [ajouter une source](SOURCES.md). Pour personnaliser le comportement, repérez d’abord où se trouve le réglage.

| Emplacement | Que régler ? |
| --- | --- |
| [Paramètres JSON](../examples/settings.json) | Dépôt, mode, concurrence, [profils et modèles](AGENTS-ACP.md), [MCP](MCP.md) et [tags](AUTOMATISATION.md) |
| [Workflow](#workflow) de chaque source | États et filtres, prompt, hooks et validations |
| [Coffre système](#données-et-secrets) | Valeurs des jetons et clés du modèle |

Pour les intégrations, consultez l’[API locale](API.md) et les [options Microsoft 365](MICROSOFT.md).

## Application

L’éditeur Configuration utilise le schéma `Settings` :

- `execution_mode` : `local` (défaut, y compris si absent dans une ancienne configuration) ou `podman`. Le sélecteur visuel et l’éditeur JSON modifient le même champ. Enregistrer avant le diagnostic.
- `sources[]` : `id` unique, `workflow` chemin absolu, `repository` chemin du dépôt, `base_ref` (défaut `HEAD`), `profile` (défaut `dcode`), `auto_launch_rules` (règles de démarrage par tag, défaut `[]`), `auto_approve_labels` (ancien format toujours accepté).
- `profiles[]` : `id` unique, `image`, `command` tableau d’arguments sans shell, `secret_env` mapping variable du modèle → référence de secret, `memory_mb` (4096), `cpus` (2), `pids` (512), `mcp_servers`, `models` (modèles proposés dans l’interface), `default_model` (modèle utilisé quand aucun n’est choisi au lancement), `model_arg` (arguments qui choisissent le modèle, par exemple `["--model", "{model}"]`).
- `max_concurrent_agents` : plafond global, défaut 2.
- `distribution` : nom de la distribution WSL, défaut `DarkFactory`.

En mode local, `command` désigne un exécutable installé sur le poste ; `image`, `memory_mb`, `cpus`, `pids` et `distribution` ne sont utilisés que par Podman. Le diagnostic local vérifie Git, les commandes des profils, les dépôts et Bash si un workflow utilise des hooks. Il ne lance jamais WSL/Podman. Les commandes reçoivent un environnement filtré, les chemins de configuration utilisateur et les secrets explicitement attachés au profil.

Les settings et les prompts personnalisés des profils sont stockés localement dans SQLite. Les politiques et les prompts des sources sont définis dans `WORKFLOW.md`. Un workflow invalide expose une erreur et bloque le dispatch concerné sans arrêter les autres sources. Le rechargement est vérifié à chaque tick (0,5 s) et avant acceptation. Les changements de connexions via l’interface exigent l’arrêt des runs actifs.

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

### Lancer un workflow explicite

```powershell
uv run dark-factory doctor
uv run dark-factory desktop
# Ou un workflow explicite, associé à un dépôt existant :
uv run dark-factory serve C:/projects/app/WORKFLOW.md --repository C:/projects/app --open
```

## Données et secrets

Les données réelles sont dans le répertoire utilisateur `DarkFactory` retourné par `platformdirs` ; la démo utilise `DarkFactory-Demo`. `--data-dir` permet de choisir un répertoire. Chaque répertoire est protégé par un verrou d’instance et possède un espace runtime distinct.

| Donnée | Emplacement |
|---|---|
| Tokens | Coffre système : Trousseau macOS, Gestionnaire d’identification Windows, Secret Service Linux ; service `dark-factory` |
| Sources, profils, tickets, résultats, noms des secrets | `factory.sqlite` dans le dossier de données (`~/Library/Application Support/DarkFactory` sous macOS) |
| Workflows générés | `workflows/<source>.md` dans ce même dossier |

Les valeurs des tokens ne sont jamais réaffichées ; **Coffre de secrets** liste leurs noms et les sources qui les utilisent. Un secret enregistré par une version antérieure n’apparaît qu’une fois utilisé par une source, le coffre ne permettant pas de lister ses entrées. Pour supprimer un token de la machine (macOS) : `security delete-generic-password -s dark-factory -a <nom>`, et le révoquer aussi côté GitHub, GitLab ou Azure DevOps.

## Erreurs et secrets

Les adaptateurs exposent des erreurs `FactoryError` avec `code`, `message`, `retryable` et éventuellement `retry_after`. Catégories : configuration, authentification, HTTP, transport, payload, pagination, rate limit. `429` respecte `Retry-After`, plafonné à une heure. Un échec de réconciliation conserve les workers actifs ; un fetch candidat en échec ne lance rien.

Un record mal formé est omis et journalisé lors de la découverte, mais fait échouer la lecture par IDs : l’orchestrateur ne doit pas confondre malformation et disparition. Une requête avec une liste d’états/IDs vide ne fait aucun appel réseau.

Références : `$ENV_NAME` ou `keyring:nom`. Les valeurs littérales sont refusées. HTTPS est obligatoire, sauf `provider.allow_http: true` explicite pour un environnement de test. Les redirections HTTP ne sont pas suivies pour ne pas déplacer les credentials vers un autre hôte.

---

[Sommaire](README.md) · [Connecter une source](SOURCES.md)
