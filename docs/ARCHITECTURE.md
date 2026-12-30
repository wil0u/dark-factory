# Architecture et décisions

[Accueil](../README.md) · [Documentation](README.md) · Développer et intégrer

Le navigateur et la fenêtre de bureau utilisent la même [API locale](API.md). L’orchestrateur décide quand lancer une tâche. Les adaptateurs traduisent les tickets et le backend prépare le dépôt de travail.

```mermaid
flowchart TD
  UI["React · navigateur ou pywebview"] <-->|REST et SSE| API["FastAPI"]
  API --> O["Orchestrateur asyncio"]
  O <--> DB[("SQLite")]
  O --> K["Coffre système"]
  O <--> A["Adaptateurs de tickets"]
  A <--> T["GitHub · GitLab · Azure DevOps"]
  A <--> M["Microsoft Graph"]
  F["Excel local"] --> A
  O --> R["Client ACP"]
  R --> L["Worktree local"]
  R --> P["Conteneur Podman"]
  L --> D["Agent"]
  P --> D
  D -.->|stdio| S["Outils MCP du profil"]
  style O fill:#dbeafe,stroke:#2563eb,color:#172554
  style D fill:#dcfce7,stroke:#15803d,color:#14532d
```

## Du ticket à la décision

Suivez le parcours dans [trackers.py](../src/dark_factory/trackers.py), [orchestrator.py](../src/dark_factory/orchestrator.py) et [store.py](../src/dark_factory/store.py).

L’orchestrateur sérialise les décisions sous un verrou asyncio. Les workers rapportent les événements et terminent leurs tentatives ; le front ne lance jamais directement un agent. SQLite conserve les accords, exclusions, revues et l’historique ; les timers et processus actifs sont éphémères.

Les identifiants de tickets sont qualifiés par fournisseur et instance. Les métadonnées `native_ref` restent opaques pour l’orchestrateur. Ajouter un fournisseur consiste à implémenter `TrackerAdapter` et à appeler `register_tracker` au démarrage d’une application personnalisée, sans modifier la logique de dispatch.

Une acceptation (manuelle par défaut, ou automatique selon `Source.auto_launch_rules`, avec compatibilité `auto_approve_labels`) capture le contenu normalisé du ticket, le hash du workflow, le routage, le profil effectif (`profile_id`, commande), le mode d’exécution, l’identifiant résolu de l’image pour Podman et, si elle est lancée avec un plan, le hash et la version du plan validé. Modifier ce plan rend l’accord caduc. Le worker résout et enregistre le commit Git juste avant de préparer le nouvel espace de travail. Les sessions en cours gardent leur prompt, leurs hooks et leur profil capturés ; la réconciliation suit l’éligibilité actuelle du board. Corrections et reprises internes conservent le profil effectif et le commit enregistré.

### Sessions, documents et décisions du graphe

Les empreintes des skills sélectionnés sont conservées sur le run. Le moteur vérifie les octets livrés avant chaque session. Le pont Podman reçoit les ressources et crée le montage en lecture seule du côté Linux. Les pièces jointes figées restent séparées des exports Git actualisables. Le manifeste de chaque StepRun référence les copies par identifiant opaque et empreinte SHA-256.

Un run en attente reste dans `running` pour réserver le worktree et permettre la réconciliation. `waiting_status` distingue `waiting_approval` et `waiting_capacity`. Seuls les runs occupant une place entrent dans le calcul des plafonds. Le serveur conserve le Future en mémoire et les décisions dans SQLite. L’action opérateur authentifiée `POST /api/v1/runs/{run_id}/steps/{step_id}/decision` attend `approval_id`, `action` (approve, reject ou cancel) et éventuellement `comment`. L’identifiant est propre à une présentation et à une tentative. Un accord périmé renvoie HTTP 409. Après redémarrage, les attentes sont interrompues. Aucun outil MCP ne valide une étape.

## Déclenchement par tag

`automation.py` résout les tags vers un profil unique, refuse les tags implicites ou nécessaires au périmètre de la source, et exige que le dernier plan créé soit validé et à jour. La vérification est répétée dans le dispatch. `Store.queue_run` écrit le run, la décision du ticket et les claims `(source_id, issue_id, tag)` de `consumed_tags` dans une seule transaction. Les anciennes approbations sont migrées une seule fois ; les champs vides ajoutés au routage ne changent pas les anciennes empreintes.

Le retrait ciblé des tags est indépendant du résultat du run : après une fin définitive ayant démarré, `cleanup_tags` relit le tracker, retire uniquement les déclencheurs et confirme leur absence. GitHub supprime chaque label ; GitLab utilise `remove_labels` ; Azure relit `System.Tags` et vérifie `/rev` avant PATCH, avec reprise bornée sur conflit. L’absence confirmée libère les claims et autorise un réajout volontaire à produire une nouvelle branche/session. Un échec ne relance jamais l’agent : `tag_cleanup` garde le diagnostic et la prochaine tentative. Les erreurs de lancement sont conservées sur le ticket (`auto_launch_status`), avec backoff exponentiel plafonné et respect de `retry_after`. Au redémarrage, les runs actifs sont interrompus, leurs claims restent durables, et seul le retrait des runs ayant démarré est réconcilié.

## Exécution locale

`build_backend` sélectionne le backend partagé par l’orchestrateur et les diagnostics CLI/HTTP. Le backend local crée les worktrees sous `<data-dir>/worktrees/<identité-dépôt>/<clé-unique>`, depuis le SHA résolu, et conserve leurs métadonnées hors du worktree. L’identité repose sur le répertoire Git commun, y compris si la source est déjà un worktree. Un verrou par dépôt sérialise les créations et suppressions ; les agents travaillent simultanément dans des branches distinctes. Les reprises valident propriétaire, chemin, branche, dépôt et baseline.

La session ACP utilise le chemin réel du worktree. Le superviseur stdlib est lancé via Python en développement ou `DarkFactoryCLI.exe --local-process` dans le paquet. Les Job Objects Windows et groupes de processus Linux permettent d’arrêter les descendants ; le superviseur surveille aussi la disparition du service parent. L’environnement est filtré, puis enrichi des secrets du profil. L’acceptation du ticket autorise les permissions ACP ponctuelles en local ; la démonstration continue à les refuser.

## Plans et reprise

Un plan (table `plans`, `src/dark_factory/plans.py`) est produit par un tour d’agent unique, en lecture seule, dans un workspace jetable : worktree et branche supprimés en local, clone supprimé en démo et en Podman, quel que soit le résultat. Les hooks du workflow ne s’exécutent pas. Le client ACP passe l’agent dans son mode « plan » s’il en annonce un (`session/set_mode`), refuse `fs/write_text_file` et toute demande de permission autre que lecture, recherche, réflexion, consultation web ou commande. Une demande de sortie du mode plan est refusée, et le plan qu’elle contient sert de réponse si l’agent n’en donne pas d’autre. En local, l’agent peut écrire sans passer par ACP : le worktree jetable reste le garde-fou. Chaque version est conservée ; une nouvelle version (agent ou opérateur) est un brouillon à valider. Un changement du titre ou de la description du ticket rend ses plans obsolètes ; un déplacement sur le board ou un changement de labels ne les touche pas.

`agents.initialize` conserve l’identité de l’agent et ses capacités `loadSession` / `sessionCapabilities.list` dans chaque run. `sessions.py` prépare une reprise externe via les routes sessions des tickets et runs. Il réutilise la validation du worktree, refuse les environnements incompatibles et les worktrees encore utilisés, puis recherche l’identifiant exact avec un client ACP qui refuse les permissions et ne crée aucune session. Zed ouvre le dossier et l’opérateur peut importer manuellement le fil. Pour Claude, la cible `zed_terminal` ouvre ce dossier dans Zed et lance la CLI en reprise dans un terminal natif séparé via `terminals.py` (nouvelle console PowerShell sous Windows, Terminal sous macOS, émulateur détecté sous Linux). Les deux lancements restent sous le verrou du moteur, après validation des applications et de la session ; une erreur de lancement partiel est signalée. La commande et l’environnement système filtré ne reprennent ni les arguments privés ni les secrets de profil. Claude peut aussi recevoir une commande de reprise échappée à copier. Aucun nouveau run ni résultat n’est écrit. Pour les anciennes exécutions, l’empreinte du profil doit établir la compatibilité.

Voir aussi la [reprise dans VS Code ou Zed](SESSIONS.md).

## Collecte et nettoyage

La collecte locale emploie un index temporaire et un bundle limité à la branche de tâche. À la clôture du ticket, après `before_remove`, un nouvel export précède `git worktree remove`. La branche est conservée. Un échec d’export préserve le worktree. Les anciennes exécutions réelles sans mode enregistré sont attribuées à Podman ; un changement de mode exige un nouveau lancement, sans conversion de workspace.

## Podman

Les workspaces Linux sont sous `~/.local/share/dark-factory/workspaces/<namespace>/<key>`. Le namespace dépend du répertoire de données hôte. Les labels de conteneurs incluent ce propriétaire : un nettoyage de reprise ne vise pas les autres instances. Tous les chemins reçus par les outils ACP sont absolus et résolus dans `/workspace`. Les secrets tracker restent sur l’hôte ; seuls les secrets explicitement attachés au profil d’agent entrent dans le conteneur.

En mode Podman, le dépôt source est transféré par bundle Git et cloné sans remote. Les hooks et les opérations Git de collecte s’exécutent dans le conteneur. Après arrêt de l’agent, ses descendants sont arrêtés avant collecte. Un export hors workspace précède le nettoyage d’un ticket terminal.

## Outils MCP

Les agents démarrent les serveurs décrits dans `session/new`. Le processus [dark-factory mcp](../src/dark_factory/mcp_server.py) lit SQLite en mode lecture seule. La création de tickets et les [actions sur le ticket courant](MCP.md#écrire-sur-le-ticket-courant) passent par les adaptateurs du fournisseur.

## Pourquoi ACP

Le SDK gère la forme JSON-RPC, la corrélation des requêtes et le framing stdio. Le client négocie ACP v1 ; ACP v2 Preview n’est pas utilisé. Les identifiants de tours du planificateur sont locaux, indépendants d’un fournisseur. La conversation est conservée pendant une tentative ; la reprise durable de conversation entre processus n’est pas promise.

- [ACP v1](https://agentclientprotocol.com/protocol/v1/overview)
- [SDK Python](https://agentclientprotocol.github.io/python-sdk/api-reference/)
- [Deep Agents ACP](https://docs.langchain.com/oss/python/deepagents/acp)
- [AgentServerACP : référence officielle](https://reference.langchain.com/python/deepagents-acp/server/AgentServerACP)
- [dcode prêt à l’emploi](https://github.com/langchain-ai/deepagents/blob/main/libs/acp/README.md)
- [Adaptateur Claude](https://github.com/agentclientprotocol/claude-agent-acp)
- [Adaptateur Pi et limites](https://github.com/svkozak/pi-acp)

Les environnements sont distincts : application Python 3.12, dcode 0.2.16 sous Python 3.14 dans son image Podman. En mode local, la version et les dépendances de l’agent sont celles de l’exécutable installé sur le poste. Les paquets LangGraph présents globalement ne sont pas importés par le backend applicatif.

## Windmill peut-il suffire ?

Oui comme plateforme alternative : une app React/Svelte peut appeler des scripts qui lisent les boards, enregistrent les décisions et pilotent les agents ACP. Cela exige de porter la logique d’orchestration et les connecteurs. Windmill ajoute serveur, workers et PostgreSQL ; son isolation doit être configurée explicitement. Les workers Windows natifs sont une fonctionnalité Enterprise.

Pour cette V1 desktop, Windmill n’est donc ni embarqué ni nécessaire. Une intégration future pourra exposer l’application via son API plutôt que dupliquer les décisions de lancement.

- [Apps Windmill](https://www.windmill.dev/docs/full_code_apps)
- [Auto-hébergement](https://www.windmill.dev/docs/advanced/self_host)
- [Isolation NSJAIL/PID](https://www.windmill.dev/docs/advanced/security_isolation)
- [Workers Windows](https://www.windmill.dev/docs/misc/windows_workers)

---

[Sommaire](README.md) · [API locale](API.md)
