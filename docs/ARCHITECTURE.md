# Architecture et décisions

```mermaid
flowchart LR
  UI[React dans pywebview ou navigateur] <-->|REST et SSE, loopback| API[FastAPI]
  API --> O[Orchestrateur asyncio]
  O --> DB[(SQLite : accords et historique)]
  O --> A[TrackerAdapter]
  A --> Azure[Azure DevOps]
  A --> GitLab[GitLab]
  O --> R[Client ACP v1]
  R --> B[Backend Podman]
  B --> C[Conteneur par tentative]
  C --> D[dcode / Claude / Pi / agent personnalisé]
  O --> K[Coffre de secrets hôte]
```

L’orchestrateur sérialise les décisions sous un verrou asyncio. Les workers rapportent les événements et terminent leurs tentatives ; le front ne lance jamais directement un agent. SQLite conserve les accords, exclusions, revues et l’historique ; les timers et processus actifs sont éphémères.

Les identifiants de tickets sont qualifiés par fournisseur et instance. Les métadonnées `native_ref` restent opaques pour l’orchestrateur. Ajouter un fournisseur consiste à implémenter `TrackerAdapter` et à appeler `register_tracker` au démarrage d’une application personnalisée, sans modifier la logique de dispatch.

Une acceptation capture : contenu normalisé du ticket, hash du workflow, routage, profil d’agent, identifiant résolu de l’image et commit Git. Les sessions en cours gardent leur prompt, leurs hooks et leur profil capturés ; la réconciliation suit l’éligibilité actuelle du board.

Les workspaces Linux sont sous `~/.local/share/dark-factory/workspaces/<namespace>/<key>`. Le namespace dépend du répertoire de données hôte. Les labels de conteneurs incluent ce propriétaire : un nettoyage de reprise ne vise pas les autres instances. Tous les chemins reçus par les outils ACP sont absolus et résolus dans `/workspace`. Les secrets tracker restent sur l’hôte ; seuls les secrets explicitement attachés au profil d’agent entrent dans le conteneur.

Le dépôt source est transféré par bundle Git et cloné sans remote. Les hooks et les opérations Git de collecte s’exécutent dans le conteneur : la configuration Git potentiellement modifiée par l’agent ne doit pas s’exécuter sur l’hôte. Après arrêt de l’agent, ses descendants sont arrêtés avant collecte. Un export hors workspace précède le nettoyage d’un ticket terminal.

## Pourquoi ACP

Le SDK gère la forme JSON-RPC, la corrélation des requêtes et le framing stdio. Le client négocie ACP v1 ; ACP v2 Preview n’est pas utilisé. Les identifiants de tours du planificateur sont locaux, indépendants d’un fournisseur. La conversation est conservée pendant une tentative ; la reprise durable de conversation entre processus n’est pas promise.

- [ACP v1](https://agentclientprotocol.com/protocol/v1/overview)
- [SDK Python](https://agentclientprotocol.github.io/python-sdk/api-reference/)
- [Deep Agents ACP](https://docs.langchain.com/oss/python/deepagents/acp)
- [AgentServerACP : référence officielle](https://reference.langchain.com/python/deepagents-acp/server/AgentServerACP)
- [dcode prêt à l’emploi](https://github.com/langchain-ai/deepagents/blob/main/libs/acp/README.md)
- [Adaptateur Claude](https://github.com/agentclientprotocol/claude-agent-acp)
- [Adaptateur Pi et limites](https://github.com/svkozak/pi-acp)

Les environnements sont distincts : application Python 3.12, dcode 0.2.16 sous Python 3.14 dans son image. Les paquets LangGraph présents globalement sur le poste ne sont pas utilisés par le backend.

## Windmill peut-il suffire ?

Oui comme plateforme alternative : une app React/Svelte peut appeler des scripts qui lisent les boards, enregistrent les décisions et pilotent les agents ACP. Cela exige de porter la logique d’orchestration et les connecteurs. Windmill ajoute serveur, workers et PostgreSQL ; son isolation doit être configurée explicitement. Les workers Windows natifs sont une fonctionnalité Enterprise.

Pour cette V1 desktop, Windmill n’est donc ni embarqué ni nécessaire. Une intégration future pourra exposer l’application via son API plutôt que dupliquer les décisions de lancement.

- [Apps Windmill](https://www.windmill.dev/docs/full_code_apps)
- [Auto-hébergement](https://www.windmill.dev/docs/advanced/self_host)
- [Isolation NSJAIL/PID](https://www.windmill.dev/docs/advanced/security_isolation)
- [Workers Windows](https://www.windmill.dev/docs/misc/windows_workers)
