# Dark Factory

Application desktop Windows et backend Python pour implémenter des tickets avec un agent **ACP**, après accord humain. Sources prises en charge : **Azure DevOps Boards**, **GitLab Boards**, **issues GitHub**, et dans Microsoft 365 les **tableaux Excel** et **listes SharePoint**, ainsi que les **fichiers Excel locaux** synchronisés par OneDrive (voir [Configuration](docs/CONFIGURATION.md#microsoft-365--excel-et-listes-sharepoint)). Les décisions et résultats sont conservés localement dans SQLite.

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

**5. Créer un token pour la source.** Un token par source, limité à son dépôt ou projet. Pour GitHub, token *fine-grained* ([créer](https://github.com/settings/personal-access-tokens/new)), **Repository access : Only select repositories** avec ce seul dépôt, et les permissions du tableau [Publier une pull request](#publier-une-pull-request) ; **Issues : Read-only** suffit si vous ne publiez pas de PR ni ne créez de tickets depuis l’application (**Issues : Read and write** pour **Nouveau ticket**). Pour GitLab : `read_api` et `read_user`, ou `api` pour créer des tickets. Pour Azure DevOps : lecture des work items (`vso.work`), ou lecture et écriture (`vso.work_write`) pour créer des tickets.

**6. Lancer l’application et ajouter la source.**

```bash
uv run dark-factory desktop        # ou : uv run dark-factory serve --open
```

Dans **Configuration**, cliquer sur **Ajouter une source** et remplir le formulaire :
- type (GitHub, GitLab, Azure DevOps) et dépôt ou board distant ; pour GitHub, `propriétaire/nom` ou l’URL du dépôt ;
- dossier local du clone Git et branche de base de chaque tâche : en général la branche vers laquelle les pull requests sont ouvertes (souvent la branche par défaut, par exemple `main` ou `dev`), voir [Branche de base](#branche-de-base) ;
- labels lançables : par exemple `dark-factory`, voir [Choisir les tickets confiés à l’agent](#choisir-les-tickets-confiés-à-lagent) ;
- agent : **Claude** ;
- nom du secret, proposé d’après la source (par exemple `github-source-ci`), et token. Le token est enregistré dans le coffre système (Trousseau macOS, Gestionnaire d’identification Windows, Secret Service Linux) et n’est jamais réaffiché ; le formulaire indique si ce nom est déjà enregistré, auquel cas le champ Token peut rester vide.

La configuration est conservée entre deux lancements : les tokens dans le coffre système, le reste dans le fichier SQLite du dossier de données (`~/Library/Application Support/DarkFactory` sous macOS). La section **Coffre de secrets** liste les noms enregistrés et les sources qui les utilisent, jamais leurs valeurs.

**Vérifier la connexion** affiche le compte reconnu et le nombre de tickets actifs, dont ceux qui vous sont assignés. **Ajouter la source** écrit le `WORKFLOW.md` dans le dossier de données de l’application, ajoute le profil Claude si besoin et enregistre la source. Lancer ensuite le diagnostic : Git, `claude-agent-acp` et la source doivent être prêts. Un profil qu’aucune source n’utilise est signalé sans bloquer.

Pour aller plus loin (hooks, commandes de validation, prompt), modifier le `WORKFLOW.md` généré, dont le chemin figure dans le JSON de Configuration, ou partir d’un exemple : [GitHub](examples/github-WORKFLOW.md), [GitLab](examples/gitlab-WORKFLOW.md), [Azure](examples/azure-WORKFLOW.md). Les clés sont décrites dans [docs/CONFIGURATION.md](docs/CONFIGURATION.md).

**7. Traiter un premier ticket.** Assigner-vous un ticket dans une colonne active du board (pour GitHub : une issue ouverte du dépôt, portant un des labels lançables), attendre le rafraîchissement (30 s par défaut) ou cliquer sur **Actualiser**, l’examiner puis l’accepter. À la fin, relire le diff, puis demander une correction, valider localement ou, pour GitHub, **Créer la PR** (voir [Publier une pull request](#publier-une-pull-request)). L’agent ne publie jamais rien lui-même et ne modifie aucun ticket.

### Retrouver un ticket

Dans **Mes tickets**, combinez le statut avec **Source** (le board configuré) et **Dépôt** (le dossier Git local).
Les compteurs suivent la source et le dépôt choisis. Si deux dépôts ont le même nom, leur chemin permet de les distinguer.
Un ticket suivi par plusieurs sources apparaît une seule fois. **Réinitialiser** rétablit la vue personnelle.

Cochez **Inclure les tickets des autres et les tickets non assignés** pour voir aussi les autres tickets actifs des boards configurés. Ils restent en lecture seule et ne comptent pas parmi les tickets à examiner. Sur un ticket libre, **M’attribuer** demande au tracker de vous l’assigner. Si plusieurs sources le proposent, choisissez d’abord la source. Une fois l’attribution confirmée, le ticket rejoint votre liste personnelle. Le lancement reste soumis aux règles du workflow et à votre accord.

Les descriptions Azure DevOps conservent leurs listes, tableaux et extraits de code. Les images et autres ressources distantes ne sont pas chargées. Le lien **Ouvrir le ticket** donne accès à la description originale.

Le menu **Thème** en haut de page suit par défaut le réglage du système. Choisissez **Clair** ou **Sombre** pour conserver le même thème sur tous les écrans, même après redémarrage.

Sur ordinateur, le bouton de menu masque ou réaffiche la navigation. Dans **Mes tickets**, **Plans** et **Exécutions**, faites glisser le séparateur ou placez le focus dessus et utilisez les flèches gauche et droite. Les trois boutons de disposition affichent la liste seule, les deux panneaux ou le détail seul. La vue partagée retrouve la largeur choisie pour chaque écran, même après redémarrage.

<details>
<summary>Exemple de revue d’un ticket Azure DevOps (données fictives)</summary>

![Vue des tickets avec filtres, panneaux réglables et description mise en forme](docs/tickets-apres.png)

[Comparer avec l’ancienne présentation](docs/tickets-avant.png)

</details>

### Choisir les tickets confiés à l’agent

Sans filtre, tout ticket actif qui vous est assigné devient lançable, y compris une décision d’architecture ou une tâche trop large. Trois garde-fous se cumulent :

1. **Assignation** : seuls les tickets assignés à l’utilisateur du token sont lançables.
2. **Label explicite (recommandé)** : réservez un label, par exemple `dark-factory`, et déclarez-le comme seul label lançable. Pour GitHub, `active_labels: [dark-factory]` ; pour GitLab et Azure DevOps, `active_columns` porte sur les colonnes du board. Les autres tickets restent visibles mais ne peuvent pas être lancés. N’apposez ce label que sur des tâches bien délimitées, vérifiables par des tests, sans décision de conception à prendre.
3. **Acceptation humaine (par défaut)** : rien ne démarre sans clic sur **Accepter**, après relecture du ticket. Dans **Configuration › Sources › Démarrage auto**, des règles peuvent associer librement un tag à un profil ACP, avec son modèle et ses serveurs MCP. Le ticket doit vous être assigné et être éligible ; son éventuel dernier plan doit être validé et à jour. Des tags vers des profils différents bloquent le lancement. Les tags déclencheurs sont retirés après la fin définitive ; leur réajout volontaire lance une nouvelle exécution indépendante. SQLite empêche les doublons après redémarrage et conserve les résultats. Les configurations historiques `auto_approve_labels` et l’option CLI restent compatibles. L’activation peut démarrer immédiatement des tickets déjà tagués. En local, les permissions ACP ponctuelles sont accordées automatiquement.

Les tags déclencheurs doivent être distincts des labels ajoutés automatiquement par la source et des tags nécessaires à l’éligibilité. Leur retrait demande les droits d’écriture du tracker. Les conflits, plans à valider et retries sont affichés dans les détails du ticket ; un retrait refusé réessaie uniquement le retrait, sans relancer l’agent. Voir [Configuration](docs/CONFIGURATION.md#démarrage-automatique-par-tags).

Pour poursuivre une conversation historique, utiliser **Reprendre la session ACP** dans **Mes tickets** ou **Exécutions** : choisir l’exécution, puis **Zed + terminal de reprise** pour ouvrir le worktree et reprendre directement la session Claude dans un terminal séparé. **Reprendre dans Zed** conserve l’import manuel via **Thread History → Import Threads** pour les agents ACP compatibles ; **Copier la commande Claude Code** reste disponible. Le worktree et l’identifiant ACP exact sont conservés ; cette reprise externe ne crée pas de run Dark Factory. Les capacités dépendent de l’agent et des applications installées. Voir [Reprise ACP](docs/CONFIGURATION.md#reprendre-une-session-acp-externe).

Les labels lançables se choisissent dans le formulaire **Ajouter une source**. Pour une source existante, modifier `active_labels` dans son `WORKFLOW.md`, dont le chemin figure dans **Sources connectées** : le changement est pris en compte au cycle suivant, sans redémarrage. Les types d’issue GitHub (`Task`, `Bug`, `Feature`) ne sont pas filtrés : un type décrit la nature d’un ticket, pas son aptitude à être confié à un agent.

`tracker.required_labels` reste disponible pour exiger plusieurs labels à la fois.

### Créer un ticket depuis l’interface

**Nouveau ticket**, en haut de Mes tickets, crée une issue (GitHub, GitLab) ou un work item (Azure DevOps) sur la source choisie : titre, description en Markdown (la consigne de l’agent) et labels. Le ticket est assigné à vous ; le label lançable de la source est ajouté s’il manque. Il apparaît aussitôt dans la liste, à examiner. **Lancer directement** vaut accord : l’agent démarre dès la création.

Le token doit avoir les droits en écriture (voir l’étape 5). **Lancer le diagnostic**, dans Configuration, vérifie pour chaque source que la création est possible, sans rien créer. Si le fournisseur ignore l’assignation ou les labels (droits insuffisants), le ticket est créé mais l’interface indique pourquoi il n’est pas lançable.

### Branche de base

Choisissez la branche cible des pull requests du dépôt (voir son `CONTRIBUTING.md`), souvent sa branche par défaut. Évitez une branche de production. Avec `HEAD`, la source suit la branche actuellement extraite dans le clone local.

Écrivez le nom exactement, casse comprise (`dev`, pas `Dev`). macOS et Windows ignorent la casse des fichiers, Git la distingue. Une référence mal écrite peut cesser d’être trouvée après un `git gc`. Le formulaire refuse un nom dont seule la casse diffère d’une branche existante et indique le bon. Le diagnostic signale une source déjà configurée ainsi.

Avant de créer un espace de travail pour un plan ou une nouvelle implémentation, Dark Factory lance un `git fetch` ciblé sur la branche distante suivie, par exemple `origin/main`. Vous pouvez aussi configurer cette référence directement. En l’absence de suivi configuré, une branche locale utilise la branche correspondante d’`origin` si sa référence de suivi existe déjà. Le fetch laisse la branche locale et les fichiers du clone intacts. En cas d’échec du fetch, l’agent ne démarre pas.

Une branche purement locale, un tag ou un SHA sont résolus localement. Les reprises et corrections conservent le commit de départ de l’exécution.

### Publier une pull request

Pour une source GitHub, une exécution terminée en mode local propose **Créer la PR** dans le détail du ticket, avec confirmation. L’application, pas l’agent :

1. commite les changements non commités du worktree avec votre identité Git (`user.name`, `user.email`) et le message `<titre> (#<numéro>)` ;
2. pousse la branche de la tâche (`dark-factory/…`) sur le dépôt GitHub avec le token de la source ; vos identifiants Git enregistrés ne sont pas utilisés ;
3. ouvre une pull request vers la branche de base, avec le compte rendu de l’agent et `Closes #<numéro>`, ou reprend celle déjà ouverte pour cette branche.

Après une correction, **Mettre à jour la PR** pousse les nouveaux commits sur la même branche. Le ticket passe en « validé » et son statut affiche le numéro de la PR. Un worktree déjà nettoyé ne peut plus être publié. Une tâche qui modifie `.github/workflows/` est refusée sans le droit Workflows : la publier à la main (voir [Après l’exécution](#après-lexécution--relire-corriger-publier)).

Permissions du token *fine-grained*, limité au seul dépôt :

| Permission | Niveau | Usage |
|---|---|---|
| Issues | Read-only | lire les issues |
| Contents | Read and write | pousser la branche de la tâche |
| Pull requests | Read and write | créer ou retrouver la PR |
| Metadata | Read-only | ajoutée automatiquement |
| Workflows | Read and write, à éviter | nécessaire seulement si une tâche modifie `.github/workflows/` ; sans elle, GitHub refuse ce push et l’erreur l’indique |

Pour séparer lecture et publication, `provider.publish_token_ref` désigne un second secret utilisé uniquement pour publier ; par défaut, `token_ref` sert aux deux.

### Tokens et persistance

Un token par source, limité à son dépôt ou projet, en lecture seule sauf pour les actions **Nouveau ticket** et **Créer la PR** : révoquer l’accès d’une source n’affecte pas les autres. Le formulaire propose un nom de secret d’après la source (`github-<source>`) et indique s’il est déjà enregistré.

Rien n’est perdu au redémarrage :

| Donnée | Emplacement |
|---|---|
| Tokens | Coffre système : Trousseau macOS, Gestionnaire d’identification Windows, Secret Service Linux ; service `dark-factory` |
| Sources, profils, tickets, résultats, noms des secrets | `factory.sqlite` dans le dossier de données (`~/Library/Application Support/DarkFactory` sous macOS) |
| Workflows générés | `workflows/<source>.md` dans ce même dossier |

Les valeurs des tokens ne sont jamais réaffichées ; **Coffre de secrets** liste leurs noms et les sources qui les utilisent. Un secret enregistré par une version antérieure n’apparaît qu’une fois utilisé par une source, le coffre ne permettant pas de lister ses entrées. Pour supprimer un token de la machine (macOS) : `security delete-generic-password -s dark-factory -a <nom>`, et le révoquer aussi côté GitHub, GitLab ou Azure DevOps.

## Utilisation réelle

1. Installer Git et un agent ACP sur le poste : la commande du profil (`dcode --acp`, `claude-agent-acp`, etc.) doit être disponible localement, ou utiliser un chemin absolu vers l’exécutable.
2. Garder le mode **Local — worktrees Git**, sélectionné par défaut. WSL et Podman ne sont pas nécessaires. Les hooks Bash nécessitent Git Bash sous Windows, ou Bash sous Linux.
3. Ouvrir Configuration et utiliser **Ajouter une source**, qui enregistre le token et écrit le workflow. Le JSON reste disponible pour les réglages avancés. Voir [examples/settings.json](examples/settings.json), [workflow Azure](examples/azure-WORKFLOW.md), [workflow GitLab](examples/gitlab-WORKFLOW.md) et [workflow GitHub](examples/github-WORKFLOW.md).
4. Choisir le modèle et les références de clés dans le profil d’agent. `dcode` est configurable avec `--model provider:model` ; avec `model_arg`, le modèle se choisit aussi dans l’interface, à chaque lancement (voir [Choix du modèle](docs/CONFIGURATION.md#choix-du-modèle)). Les noms de modèles de l’exemple sont à adapter à ceux accessibles dans votre compte.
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

**Détecté → accepté → en file → en cours → à revoir → validé (puis, pour GitHub, publié en PR).**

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

La revue locale ne ferme pas le ticket. L’agent ne reçoit jamais les credentials du board et ne publie rien ; seule l’action **Créer la PR** de l’opérateur publie une branche, pour les sources GitHub en mode local (voir [Publier une pull request](#publier-une-pull-request)). GitLab et Azure DevOps : exports uniquement.

### Planifier avant d’implémenter

Depuis la fiche d’un ticket, **Générer un plan** confie le ticket à l’agent sans lui laisser modifier le code : il l’analyse, en lecture seule, dans un worktree jetable supprimé ensuite, et rend un plan en Markdown. L’onglet **Plans** permet ensuite de :

- relire le plan, le **modifier** à la main (éditeur Markdown avec aperçu) ou **demander une révision** à l’agent avec vos commentaires ;
- comparer les versions dans **Historique** ;
- **valider** le plan, puis **Implémenter avec ce plan** (aussi depuis la fiche du ticket) ;
- **publier** le plan en commentaire sur le ticket, pour que l’équipe le lise dans le tracker.

Quand Claude demande **Approve Plan**, Dark Factory conserve le plan reçu comme brouillon et refuse de quitter le mode lecture seule. Vous pouvez relire et valider ce brouillon dans **Plans**. Seule l’action **Implémenter avec ce plan** lance le travail avec cette version.

Chaque étape a son modèle : « Modèle du plan » pour la génération et les révisions, « Modèle d’implémentation » pour l’exécution, par exemple un modèle fort pour planifier et un modèle rapide pour coder.

Le plan validé est transmis à l’agent dans le prompt (variable `{{ plan }}` du workflow, ou ajouté à la fin). Modifier le plan après le lancement rend l’exécution caduque ; modifier le titre ou la description du ticket rend le plan obsolète. Une génération occupe une place d’agent, comme une exécution.

### Après l’exécution : relire, corriger, publier

Le détail du ticket (onglets Résultat et Diff) regroupe les actions de fin d’exécution :

| Élément | Rôle |
|---|---|
| **Statut « Résultat validé — … »** | Indique si le résultat validé est encore local (« branche locale, pas encore publiée ») ou publié (« PR #n ouverte vers `dev` »). |
| **Nom de branche** `dark-factory/…` | Branche de la tâche dans le dépôt local ; c’est elle que la PR publie. |
| **Exporter le patch** (`changes.patch`) | Toutes les modifications depuis le commit de départ, commitées ou non. À relire ou appliquer ailleurs avec `git apply`. |
| **Exporter les commits** (`changes.bundle`) | Les commits de la branche avec leur historique, récupérables dans un autre clone avec `git fetch changes.bundle <branche>`, sans passer par GitHub. |
| **Créer la PR** | GitHub uniquement : commit des changements restants, push de la branche, ouverture de la PR vers la branche de base. Voir [Publier une pull request](#publier-une-pull-request). |
| **Mettre à jour la PR** | Après une correction : pousse les nouveaux commits sur la même branche, donc la même PR. |
| **Demander une correction** | L’agent reprend le même worktree et la même branche avec votre consigne, sans repartir de zéro. Il reçoit l’historique des exécutions précédentes : ses rapports, vos corrections antérieures, les fichiers modifiés et les validations en échec. Relire ensuite le nouveau diff, puis mettre à jour la PR. |
| **Valider localement** | Enregistre la relecture sans rien publier (sources GitLab et Azure DevOps, ou publication manuelle). Publier une PR valide aussi le ticket. |

Dans **Mes tickets** et **Exécutions**, **Ouvrir le worktree** affiche le dossier local dans l’explorateur du système. Vous pouvez aussi copier son chemin ou l’ouvrir dans **VS Code** ou **Zed** si l’application est détectée. Sous macOS et Linux, rendez la commande `code`, `zed` ou `zeditor` accessible dans le PATH de Dark Factory. L’éditeur ouvre les fichiers actuels, sans reprendre la conversation ACP. Une modification manuelle peut affecter le travail en cours et la prochaine publication.

Ces actions concernent les worktrees locaux encore présents. Les exports sont régénérés à la fin de chaque exécution, corrections comprises. Ils restent disponibles après le nettoyage du worktree.

**Publication manuelle.** Si **Créer la PR** est refusé parce que la tâche modifie `.github/workflows/` et que le token n’a pas le droit Workflows (ce qui est recommandé), publier depuis le chemin du worktree affiché dans l’onglet Résultat, avec votre propre compte, après avoir relu le workflow :

```bash
cd "<chemin du worktree>"
git push -u origin HEAD
gh pr create --base dev --title "<titre>" --body "Closes #<numéro>"
```

L’application ne connaît pas une PR publiée ainsi : **Mettre à jour la PR** n’apparaît pas, poussez les corrections de la même façon.

Le worktree reste disponible pendant la revue, les reprises et les corrections. Quand le ticket passe dans un état terminal du workflow, les exports sont actualisés puis le worktree est retiré ; sa branche et les exports sont conservés. Un échec d’export diffère le nettoyage. Voir [git worktree](https://git-scm.com/docs/git-worktree).

## Agents et isolation

Le noyau pilote ACP v1 en stdio, avec le SDK Python `agent-client-protocol==1.1.0`. Il prend en charge les sessions, événements, permissions, fichiers et terminaux. Les appels délégués s’exécutent dans le worktree local ou le conteneur de l’agent, selon le mode choisi. Les flux privés de raisonnement ne sont pas conservés. Pour un agent Deep Agents personnalisé, voir le [guide ACP officiel](https://docs.langchain.com/oss/python/deepagents/acp) et la [référence AgentServerACP](https://reference.langchain.com/python/deepagents-acp/server/AgentServerACP).

| Profil | Exécutable | Statut |
|---|---|---|
| dcode | `dcode --acp` | Profil par défaut, installation locale ou image Python 3.14 dédiée |
| Claude | `claude-agent-acp` | Adaptateur externe, connexion locale ou clé Anthropic |
| Antigravity (Gemini) | `agy acp` | CLI Antigravity locale (`agy acp --login`), utilise les modèles Gemini du compte Antigravity |
| Pi | `pi-acp` | Expérimental, versions verrouillées dans l’image |
| Personnalisé | Commande et arguments configurables | Exécutable local ; pour Podman, image Linux avec Python 3, Git et Bash |

Chaque profil peut fournir des serveurs MCP à l’agent (Configuration › MCP, voir [CONFIGURATION.md](docs/CONFIGURATION.md#serveurs-mcp-des-agents)) ; Pi ne les transmet pas au modèle, ce que l’interface signale. Dark Factory est lui-même un serveur MCP, en lecture seule par défaut : `claude mcp add dark-factory -- dark-factory mcp` permet à Claude Code de consulter les tickets suivis, leurs plans et les exécutions ; avec `--allow-write`, il peut aussi créer des tickets, avec interdiction des tags de déclenchement pour éviter un lancement indirect par un agent. En mode Podman, l’authentification des profils repose sur des clés API ; les connexions par abonnement du poste Windows ne sont pas copiées dans les conteneurs. En local, les chemins de configuration utilisateur sont disponibles, selon les capacités de l’agent installé.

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
