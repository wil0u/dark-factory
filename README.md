# Dark Factory

Application desktop Windows et backend Python pour implémenter des tickets avec un agent **ACP**, après accord humain. Sources prises en charge : **Azure DevOps Boards**, **GitLab Boards** et **issues GitHub**. Les décisions et résultats sont conservés localement dans SQLite.

## Démarrage rapide

Prérequis de développement : Python 3.12 géré par [uv](https://docs.astral.sh/uv/), Git et Node 22.12+.

```powershell
uv sync --frozen --extra desktop
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
uv run dark-factory desktop --demo
```

L’interface compilée (`src/dark_factory/static/`) n’est pas versionnée : elle est générée par `npm run build`, à relancer après chaque modification de `frontend/`. Sans elle, le serveur affiche une page invitant à la construire.

La démonstration crée son propre dépôt Git et trois tickets fictifs. L’agent déterministe communique réellement en ACP et produit un patch ; **aucun modèle ni board distant n’est appelé et aucune sandbox n’est testée par cette démonstration**. Le bandeau de l’interface l’indique explicitement.

Pour utiliser un navigateur plutôt que la fenêtre desktop :

```powershell
uv run dark-factory serve --demo --open
```

Le lien affiché par le serveur contient un jeton de connexion local dans son fragment. Le front le retire immédiatement et utilise ensuite un cookie HttpOnly/SameSite Strict. Ne publiez pas ce lien. Le backend écoute uniquement sur `127.0.0.1`.

## Du clonage au premier ticket, pas à pas

Ce parcours utilise le mode local (worktrees Git) avec Claude comme agent. Les commandes sont données pour macOS/Linux ; sous Windows, remplacer `npm` par `npm.cmd`.

**1. Prérequis.** Installer Git, [uv](https://docs.astral.sh/uv/) et Node 22.12+. Vérifier :

```bash
git --version && uv --version && node --version
```

**2. Cloner et construire.**

```bash
git clone <url-du-dépôt> dark-factory && cd dark-factory
uv sync --frozen --extra desktop
npm --prefix frontend ci
npm --prefix frontend run build
```

**3. Vérifier avec la démo** (aucun board ni modèle appelé) :

```bash
uv run dark-factory serve --demo --open
```

**4. Installer l’adaptateur ACP de Claude.** Claude Code seul (`claude`) ne suffit pas : Dark Factory dialogue en ACP, et c’est l’[adaptateur](https://github.com/agentclientprotocol/claude-agent-acp) `claude-agent-acp` qui traduit ACP vers Claude.

```bash
npm install -g @agentclientprotocol/claude-agent-acp
which claude-agent-acp
```

Authentification, au choix :
- **Connexion Claude Code existante** : en mode local, l’agent reçoit votre répertoire utilisateur ; si `claude` est déjà connecté sur le poste, aucun secret n’est à déclarer (`secret_env` vide).
- **Clé API** : enregistrer la clé dans Configuration sous le nom `anthropic`, puis ajouter `"secret_env": {"ANTHROPIC_API_KEY": "keyring:anthropic"}` au profil. Une référence déclarée mais non renseignée bloque le lancement.

**5. Préparer le workflow du dépôt cible.** Copier [examples/github-WORKFLOW.md](examples/github-WORKFLOW.md), [examples/gitlab-WORKFLOW.md](examples/gitlab-WORKFLOW.md) ou [examples/azure-WORKFLOW.md](examples/azure-WORKFLOW.md) dans le dépôt à traiter, par exemple `/Users/moi/projets/app/WORKFLOW.md`, et remplacer les valeurs `YOUR_…` (dépôt, projet, board, colonnes). Pour GitHub, créer un token *fine-grained* limité au dépôt avec la seule permission **Issues : lecture**. Les clés attendues sont décrites dans [docs/CONFIGURATION.md](docs/CONFIGURATION.md). Le token du board y est référencé (`token_ref: keyring:gitlab-personal`), jamais écrit en clair.

**6. Lancer l’application et configurer.**

```bash
uv run dark-factory desktop        # ou : uv run dark-factory serve --open
```

Dans **Configuration** :
1. Avec **Enregistrer le secret**, stocker le token du board sous le nom utilisé par `token_ref` (ici `gitlab-personal`). Il est stocké dans le coffre système (Trousseau macOS, Gestionnaire d’identification Windows, Secret Service Linux).
2. Remplacer le JSON par une configuration de ce type, avec des chemins absolus :

```json
{
  "execution_mode": "local",
  "sources": [
    {"id": "gitlab", "workflow": "/Users/moi/projets/app/WORKFLOW.md", "repository": "/Users/moi/projets/app", "profile": "claude"}
  ],
  "profiles": [
    {"id": "claude", "command": ["claude-agent-acp"], "secret_env": {}}
  ],
  "max_concurrent_agents": 2
}
```

3. **Enregistrer la configuration**, puis lancer le diagnostic : Git, l’agent `claude-agent-acp` et le dépôt doivent être prêts. En ligne de commande : `uv run dark-factory doctor`.

Le raccourci `serve WORKFLOW.md --repository …` crée une source liée au profil `dcode` par défaut : avec Claude, passer par la Configuration comme ci-dessus.

**7. Traiter un premier ticket.** Assigner-vous un ticket dans une colonne active du board (pour GitHub : une issue ouverte du dépôt, avec un des `active_labels` s’ils sont définis), attendre le rafraîchissement (30 s par défaut) ou cliquer sur **Actualiser**, l’examiner puis l’accepter. À la fin, relire le diff et récupérer `changes.patch` (voir [Parcours et résultats](#parcours-et-résultats)). Aucun ticket n’est modifié et aucune branche n’est publiée.

## Utilisation réelle

1. Installer Git et un agent ACP sur le poste : la commande du profil (`dcode --acp`, `claude-agent-acp`, etc.) doit être disponible localement, ou utiliser un chemin absolu vers l’exécutable.
2. Garder le mode **Local — worktrees Git**, sélectionné par défaut. WSL et Podman ne sont pas nécessaires. Les hooks Bash nécessitent Git Bash sous Windows, ou Bash sous Linux.
3. Ouvrir Configuration, enregistrer les tokens dans le coffre système, puis configurer un workflow et un dépôt par source. Voir [examples/settings.json](examples/settings.json), [workflow Azure](examples/azure-WORKFLOW.md), [workflow GitLab](examples/gitlab-WORKFLOW.md) et [workflow GitHub](examples/github-WORKFLOW.md).
4. Choisir le modèle et les références de clés dans le profil d’agent. `dcode` est configurable avec `--model provider:model`. Les noms de modèles de l’exemple sont à adapter à ceux accessibles dans votre compte.
5. Enregistrer la configuration, vérifier le diagnostic, puis examiner et accepter un ticket. En mode local, cette acceptation autorise les demandes ACP ponctuelles de l’agent sur votre machine.

Pour l’isolation optionnelle, choisir **Isolé — Podman** (`execution_mode: "podman"`). Sous Windows, préparer la distribution **DarkFactory** avec `scripts/bootstrap-wsl.ps1`, puis construire les images avec `scripts/build-images.sh dcode` dans cette distribution sous l’utilisateur `darkfactory`. Sous Linux, utiliser Podman rootless. L’image est résolue en identifiant immuable lors de l’acceptation, sans téléchargement implicite au lancement.

```powershell
uv run dark-factory doctor
uv run dark-factory desktop
# Ou un workflow explicite, associé à un dépôt existant :
uv run dark-factory serve C:/projects/app/WORKFLOW.md --repository C:/projects/app --open
```

Une source sans configuration valide reste visible comme erreur ; les autres peuvent fonctionner. L’ajout initial de sources se fait avec l’éditeur JSON de Configuration. Les secrets ne sont pas inclus dans ce JSON : utilisez `keyring:nom` ou `$ENV_NAME`.

Les données réelles sont dans le répertoire utilisateur `DarkFactory` retourné par `platformdirs` ; la démo utilise `DarkFactory-Demo`. `--data-dir` permet de choisir un répertoire. Chaque répertoire est protégé par un verrou d’instance et possède un espace runtime distinct.

## Parcours et résultats

**Détecté → accepté → en file → en cours → à revoir → validé localement.**

- Double acceptation : une seule tentative en file/en cours pour le ticket.
- Changement du ticket ou de sa configuration avant lancement : accord devenu caduc.
- Erreur transitoire : reprise avec backoff exponentiel plafonné, tant que l’accord reste valide.
- Perte d’assignation ou d’éligibilité : annulation et conservation des résultats récupérables.
- Redémarrage : les tentatives précédemment actives/en file demandent une reprise explicite.
- Ticket clos dans le board (état terminal du workflow, par exemple issue fermée au merge de sa PR) : statut **Terminé**, quel que soit le statut précédent ; une tâche encore active est d’abord annulée. Rouvert, il redevient **À examiner**.
- Fin normale : le mode desktop `local_review` arrête les relances jusqu’à une décision humaine. Cela ne garantit pas la réussite fonctionnelle.

En mode local, chaque nouvelle tâche reçoit une branche et un worktree Git distincts depuis le commit accepté. Le worktree contient sa propre copie des fichiers et partage l’historique Git du dépôt ; les changements non commités du répertoire principal ne sont pas copiés. Les agents peuvent travailler en parallèle sur le même dépôt. Podman conserve ses clones séparés. Le front affiche la branche, le chemin du worktree et les exports `changes.patch` et `changes.bundle`. **Le patch contient aussi les changements non commités ; le bundle transporte les commits existants de la branche de tâche.** Les appliquer dans une branche de revue, après vérification :

```bash
git apply --check /path/to/changes.patch
git apply /path/to/changes.patch
```

La revue locale ne ferme pas le ticket et ne crée pas de PR/MR. La V1 ne publie pas de branche et ne fournit pas de credentials de board à l’agent.

Le worktree reste disponible pendant la revue, les reprises et les corrections. Quand le ticket passe dans un état terminal du workflow, les exports sont actualisés puis le worktree est retiré ; sa branche et les exports sont conservés. Un échec d’export diffère le nettoyage. Voir [git worktree](https://git-scm.com/docs/git-worktree).

## Agents et isolation

Le noyau pilote ACP v1 en stdio, avec le SDK Python `agent-client-protocol==1.1.0`. Il prend en charge les sessions, événements, permissions, fichiers et terminaux. Les appels délégués s’exécutent dans le worktree local ou le conteneur de l’agent, selon le mode choisi. Les flux privés de raisonnement ne sont pas conservés. Pour un agent Deep Agents personnalisé, voir le [guide ACP officiel](https://docs.langchain.com/oss/python/deepagents/acp) et la [référence AgentServerACP](https://reference.langchain.com/python/deepagents-acp/server/AgentServerACP).

| Profil | Exécutable | Statut |
|---|---|---|
| dcode | `dcode --acp` | Profil par défaut, installation locale ou image Python 3.14 dédiée |
| Claude | `claude-agent-acp` | Adaptateur externe, clé Anthropic distincte |
| Pi | `pi-acp` | Expérimental, versions verrouillées dans l’image |
| Personnalisé | Commande et arguments configurables | Exécutable local ; pour Podman, image Linux avec Python 3, Git et Bash |

Pi ne transmet pas directement les serveurs MCP dans l’adaptateur retenu. Aucun outil tracker MCP n’est donc nécessaire au parcours initial. En mode Podman, l’authentification des profils repose sur des clés API ; les connexions par abonnement du poste Windows ne sont pas copiées dans les conteneurs. En local, les chemins de configuration utilisateur sont disponibles, selon les capacités de l’agent installé.

Le mode local exécute les commandes du profil sur le poste, avec un environnement filtré et les secrets du profil. Les demandes ACP `allow_once` sont accordées et journalisées pour la tâche acceptée. Les accès fichiers délégués sont limités au worktree ; les commandes natives disposent des droits de l’utilisateur. Les worktrees séparent les fichiers et branches, sans constituer une sandbox. Les processus descendants sont arrêtés avant la collecte et lors d’une annulation, avec des Job Objects sous Windows et des groupes de processus sous Linux.

Le mode isolé utilise Podman rootless sous Linux, ou dans WSL 2 sous Windows : conteneur par tentative, capacités supprimées, racine en lecture seule, limites mémoire/CPU/processus et environnement filtré. Les demandes `allow_once` y sont également accordées ; la démo les refuse. Un runtime isolé non opérationnel bloque ce mode sans basculer implicitement en local. Le réseau sortant reste disponible pour les modèles et les dépendances.

Le mode local permet de travailler sur les projets Windows natifs. Le mode Podman exige des projets exécutables sous Linux. WSL/Podman partage le noyau Linux de sa VM et ne constitue pas une micro-VM par ticket.

## Tests et build Windows

```powershell
uv sync --frozen --extra desktop --extra build
uv run ruff check src tests scripts
uv run pytest -q
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
./scripts/build-desktop.ps1
```

Le build produit `dist/DarkFactory/DarkFactory.exe` et `DarkFactoryCLI.exe`. Le second fournit une console pour le backend autonome et les sous-processus de démonstration et de supervision locale. Distribuer **le dossier complet**, pas seulement un `.exe`. WebView2 et Git restent des prérequis du poste. Les exécutables d’agents locaux et leurs dépendances doivent être installés séparément ; les runtimes Linux et images sont nécessaires uniquement au mode Podman. Le paquet applicatif embarque son propre Python.

Test du paquet construit :

```powershell
$env:DF_FROZEN_EXE = (Resolve-Path dist/DarkFactory/DarkFactoryCLI.exe).Path
uv run pytest -q tests/test_frozen.py
```

Le test Podman réel est opt-in : `DF_RUN_SANDBOX=1 uv run pytest -m sandbox`. Les tests des adaptateurs utilisent des réponses HTTP simulées ; ils ne prouvent pas la compatibilité avec votre organisation réelle. Les tests nécessitant un environnement non configuré sont marqués **skipped**.

Pour un smoke test en lecture seule sur un vrai board, définir `DF_LIVE_WORKFLOW` avec le chemin du workflow configuré et exécuter `uv run pytest -m integration`.

Pour reprendre ou évaluer l’implémentation : [architecture](docs/ARCHITECTURE.md), [configuration et contrats](docs/CONFIGURATION.md), [adaptation de la spec et limites](docs/CONFORMANCE.md).

## Licence

Dark Factory est distribué sous la [licence Apache 2.0](LICENSE). Les contributions proposées par pull request sont acceptées sous cette même licence (section 5 de la licence).
