# Dépannage

[Accueil](../README.md) · [Documentation](README.md) · Utiliser Dark Factory

Dans **Configuration**, enregistrez les réglages puis lancez le diagnostic. Depuis le dépôt, utilisez `uv run dark-factory doctor`. Identifiez la source concernée avant de modifier un profil partagé.

| Symptôme | Première vérification |
| --- | --- |
| Le navigateur demande de construire l’interface | Relancez `npm --prefix frontend run build` depuis la racine après [installation](DEMARRAGE.md). |
| Agent installé, connexion refusée | Pour `agent_auth_required`, connectez-vous dans le terminal, puis [vérifiez la connexion](AGENTS-ACP.md#connexion-des-agents) et relancez la tâche. |
| Ticket introuvable | Réinitialisez les [filtres](TICKETS.md), contrôlez le compte et l’état actif, puis actualisez. |
| Échec de `git fetch` | Contrôlez la casse et les droits Git sur la [branche de base](SOURCES.md#branche-de-base). |
| Ticket tagué sans lancement | Vérifiez le dernier plan, le profil choisi et les [conflits de tags](AUTOMATISATION.md). |
| Bandeau « Le worktree a été modifié » | [Actualisez le diff](REVUE.md#après-une-modification-dans-léditeur) et relancez les tests concernés. |
| La PR est refusée | Vérifiez les [droits du jeton de publication](REVUE.md#publier-une-pull-request) et la présence du worktree. |
| `source_file_missing` | Vérifiez la disponibilité du [fichier Excel](MICROSOFT.md#excel-local) sur le disque. |
| `invalid_grant` | Reconnectez le compte [Microsoft 365](MICROSOFT.md#microsoft-graph). |
| MCP ne retrouve pas le secret sous Linux | Vérifiez la session du [trousseau Linux](MCP.md#écrire-sur-le-ticket-courant) et le nom du secret. |

Pour signaler une erreur, indiquez le mode, la source, le code d’erreur et les étapes suivies. Masquez les secrets et l’URL locale de connexion.

---

[Reprendre une session ACP](SESSIONS.md) · [Sommaire](README.md)
