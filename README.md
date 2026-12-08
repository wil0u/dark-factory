# Dark Factory

Application desktop Windows et backend Python pour implémenter des tickets avec un agent **ACP**, après accord humain. Sources initiales : **Azure DevOps Boards** et **GitLab Boards**. Les décisions et résultats sont conservés localement dans SQLite.

## Démarrage rapide

Prérequis de développement : Python 3.12 géré par [uv](https://docs.astral.sh/uv/), Git et Node 22.12+.

```powershell
uv sync --frozen --extra desktop
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
uv run dark-factory desktop --demo
```

La démonstration crée son propre dépôt Git et trois tickets fictifs. L’agent déterministe communique réellement en ACP et produit un patch ; **aucun modèle ni board distant n’est appelé et aucune sandbox n’est testée par cette démonstration**. Le bandeau de l’interface l’indique explicitement.

Pour utiliser un navigateur plutôt que la fenêtre desktop :

```powershell
uv run dark-factory serve --demo --open
```

Le lien affiché par le serveur contient un jeton de connexion local dans son fragment. Le front le retire immédiatement et utilise ensuite un cookie HttpOnly/SameSite Strict. Ne publiez pas ce lien. Le backend écoute uniquement sur `127.0.0.1`.

## Utilisation réelle

1. Préparer la distribution **DarkFactory** avec `scripts/bootstrap-wsl.ps1`. WSL 2 doit être installé ; le script ne modifie pas les distributions personnelles et ne lance jamais `wsl --shutdown`.
2. Construire au moins une image avec `scripts/build-images.sh dcode` **dans la distribution**, sous l’utilisateur `darkfactory`. Les répertoires `images` et le script doivent y être transférés, puisque l’accès aux disques Windows est désactivé. Les profils `claude` et `pi` utilisent la même commande de construction.
3. Ouvrir Configuration, enregistrer les tokens dans le coffre système, puis configurer un workflow et un dépôt par source. Voir [examples/settings.json](examples/settings.json), [workflow Azure](examples/azure-WORKFLOW.md) et [workflow GitLab](examples/gitlab-WORKFLOW.md).
4. Choisir le modèle et les références de clés dans le profil d’agent. `dcode` est configurable avec `--model provider:model`. Les noms de modèles de l’exemple sont à adapter à ceux accessibles dans votre compte.
5. Vérifier le diagnostic, puis examiner et accepter un ticket. L’image est résolue en identifiant immuable lors de l’acceptation. Aucun téléchargement implicite d’image n’a lieu au lancement.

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
- Fin normale : le mode desktop `local_review` arrête les relances jusqu’à une décision humaine. Cela ne garantit pas la réussite fonctionnelle.

Le dépôt source et ses changements non commités restent intacts. Le commit accepté est cloné dans un workspace séparé. Le front permet d’exporter `changes.patch`, `changes.bundle` et de consulter le diff. **Le patch contient aussi les changements non commités ; le bundle transporte les commits existants.** Les appliquer dans une branche de revue, après vérification :

```bash
git apply --check /path/to/changes.patch
git apply /path/to/changes.patch
```

La revue locale ne ferme pas le ticket et ne crée pas de PR/MR. La V1 ne publie pas de branche et ne fournit pas de credentials de board à l’agent.

## Agents et isolation

Le noyau pilote ACP v1 en stdio, avec le SDK Python `agent-client-protocol==1.1.0`. Il prend en charge les sessions, événements, permissions, fichiers et terminaux. Les appels délégués s’exécutent dans le même conteneur que l’agent. Les flux privés de raisonnement ne sont pas conservés.

| Profil | Exécutable | Statut |
|---|---|---|
| dcode | `dcode --acp` | Profil par défaut, image Python 3.14 dédiée |
| Claude | `claude-agent-acp` | Adaptateur externe, clé Anthropic distincte |
| Pi | `pi-acp` | Expérimental, versions verrouillées dans l’image |
| Personnalisé | Commande et arguments configurables | Image Linux avec Python 3, Git et Bash requis pour les opérations runtime |

Pi ne transmet pas directement les serveurs MCP dans l’adaptateur retenu. Aucun outil tracker MCP n’est donc nécessaire au parcours initial. L’authentification initiale des profils repose sur des clés API ; les connexions par abonnement du poste Windows ne sont pas copiées dans les conteneurs.

En usage réel : Podman rootless sous Linux, ou dans WSL 2 sous Windows. Conteneur par tentative, capacités supprimées, racine en lecture seule, limite mémoire/CPU/processus, workspace propre au ticket, environnement filtré. Les requêtes d’autorisation sont approuvées une fois uniquement dans le backend isolé ; la démo les refuse. Un runtime non opérationnel bloque le lancement. Le réseau sortant est disponible pour les modèles et les dépendances.

Les dépôts doivent être exécutables et testables sous Linux. Les projets nécessitant un environnement Windows natif demandent un autre backend d’exécution. WSL/Podman partage le noyau Linux de sa VM et ne constitue pas une micro-VM par ticket.

## Tests et build Windows

```powershell
uv sync --frozen --extra desktop --extra build
uv run ruff check src tests scripts
uv run pytest -q
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
./scripts/build-desktop.ps1
```

Le build produit `dist/DarkFactory/DarkFactory.exe` et `DarkFactoryCLI.exe`. Le second fournit une console pour le backend autonome et le sous-processus de démonstration ACP. Distribuer **le dossier complet**, pas seulement un `.exe`. WebView2 et Git restent des prérequis du poste ; les runtimes Linux et images d’agents sont installés séparément. Python et Node ne sont pas nécessaires pour exécuter le paquet construit.

Test du paquet construit :

```powershell
$env:DF_FROZEN_EXE = (Resolve-Path dist/DarkFactory/DarkFactoryCLI.exe).Path
uv run pytest -q tests/test_frozen.py
```

Le test Podman réel est opt-in : `DF_RUN_SANDBOX=1 uv run pytest -m sandbox`. Les tests des adaptateurs utilisent des réponses HTTP simulées ; ils ne prouvent pas la compatibilité avec votre organisation réelle. Les tests nécessitant un environnement non configuré sont marqués **skipped**.

Pour un smoke test en lecture seule sur un vrai board, définir `DF_LIVE_WORKFLOW` avec le chemin du workflow configuré et exécuter `uv run pytest -m integration`.

Pour reprendre ou évaluer l’implémentation : [architecture](docs/ARCHITECTURE.md), [configuration et contrats](docs/CONFIGURATION.md), [adaptation de la spec et limites](docs/CONFORMANCE.md).
