# API locale

[Accueil](../README.md) · [Documentation](README.md) · Développer et intégrer

Le serveur écoute sur `127.0.0.1`. Les chemins ci-dessous sont relatifs à `/api/v1`. Utilisez le cookie de session ou `Authorization: Bearer <jeton local>`. Le client web ouvre une session via `POST /session`. Voir les [routes FastAPI](../src/dark_factory/api.py) pour les schémas exacts.

[État](#état-et-événements) · [Tickets](#tickets-et-plans) · [Exécutions](#exécutions) · [Configuration](#configuration)

## État et événements

- `GET /state`, `/issues`, `/issues/{id}`, `/runs`, `/runs/{id}`, `/settings`.
- `GET /state` fournit le chemin du dépôt local dans `sources[].repository`, les règles effectives dans `auto_launch_rules`, les anciens `auto_approve_labels`, les tags interdits dans `forbidden_auto_launch_tags` et l’éventuelle `automation_error`. Le champ `remote` identifie le projet ou board distant. Les tickets peuvent appartenir à plusieurs sources (`source_ids`).
- `PATCH /layout` enregistre localement les préférences d’affichage dans SQLite, indépendamment des paramètres des agents. Chaque champ est facultatif. `theme` accepte `system` (par défaut), `light` ou `dark`. `sidebar_closed` masque le menu et `tickets`, `plans`, `executions` indiquent la largeur de la liste en pourcentage (25 à 70). `GET /state` renvoie les valeurs enregistrées dans `layout`.
- `POST /refresh` : déclencheur asynchrone coalescé ; `GET /events` : SSE avec reprise par `Last-Event-ID`.
- `GET /{issue_identifier}` : alias de lecture recommandé par la spec, après les routes réservées.

Les erreurs métier utilisent `{error:{code,message,retryable}}`. Les erreurs de validation de schéma FastAPI utilisent HTTP 422. Aucun serveur distant multi-utilisateur n’est fourni.

`GET /state` expose `execution_mode`. Les nouvelles exécutions exposent aussi ce champ ; leur `workspace` comporte `branch` et `repository` pour le mode local. Après nettoyage, `workspace` devient `null`, `workspace_removed` vaut `true` et la branche reste consultable dans les artefacts. Aucun changement de route n’est nécessaire.

## Tickets et plans

- `POST /issues/{id}/decision` : `{action, message?, model?, plan_id?, workflow_id?}` ; actions `approve`, `ignore`, `cancel`, `resume`, `correct`, `review`. `model` vide : modèle par défaut (voir « Choix du modèle »). `plan_id` (avec `approve`) lance l’implémentation avec ce plan, qui doit être validé et appartenir au ticket.
- `POST /sources/{id}/issues` : crée un ticket sur le tracker de la source (`title`, `description` Markdown, `labels`, `launch`), assigné à l’utilisateur du token, puis l’observe aussitôt et relance l’actualisation de la source. Avec `launch: true` et un ticket éligible, il est accepté et lancé comme avec `approve`. Même avec `launch: false`, si le ticket éligible porte un tag configuré dans `auto_launch_rules` ou `auto_approve_labels` de la source, il est mis en file automatiquement (`trigger: "auto"`). Réponse : `{ticket, run, warning}` ; `warning` explique pourquoi un ticket créé n’est pas encore lançable (assignation ignorée, label ou colonne inactifs, état). `GET /state` indique pour chaque source `can_create`. Refus du fournisseur : `tracker_write_denied` (droits du token) ou `issue_create_error`.
- `GET /board/others` renvoie les tickets actifs des sources du dernier cycle réussi qui ne sont pas assignés au compte de la source. Ces aperçus restent en mémoire, hors de la file personnelle et du serveur MCP. `assignment` vaut `unassigned` pour un ticket libre ou `other` pour un ticket déjà attribué.
- `POST /sources/{source_id}/issues/{issue_id}/assign` relit un ticket libre avant de l’attribuer au compte du token. L’application attend la confirmation du tracker et n’exécute aucun agent. GitHub utilise [l’ajout d’un responsable](https://docs.github.com/en/rest/issues/assignees#add-assignees-to-an-issue) avec Issues en écriture. Azure DevOps [vérifie la révision](https://learn.microsoft.com/en-us/rest/api/azure/devops/wit/work-items/update?view=azure-devops-rest-7.1) avec Work items en écriture. GitLab utilise [la mutation GraphQL `issueSetAssignees`](https://docs.gitlab.com/api/graphql/reference/mutations/#issuesetassignees) en mode `APPEND` pour préserver les assignations concurrentes. Le scope `api` et le droit d’assignation sont nécessaires.

### Plans

- `GET /plans` (filtre `?issue_id=`), `GET /plans/{id}`
- `POST /issues/{id}/plans` `{model?}` génère un nouveau plan (sans `model` : `default_model` du profil)
- `PUT /plans/{id}` `{content}` enregistre une version écrite à la main
- `POST /plans/{id}/revise` `{comment, model?}` demande une nouvelle version à l’agent (sans `model` : celui de la génération précédente)
- `POST /plans/{id}/validate` valide la dernière version d’un brouillon
- `POST /plans/{id}/publish` publie le plan en commentaire sur le ticket (la version validée, sinon la dernière) et l’enregistre dans `published` (`version`, `validated`, `url`, `published_at`)
- `POST /plans/{id}/cancel` arrête une génération.

La publication demande le droit d’écrire sur le tracker (GitHub : Issues read and write ; GitLab : scope `api` ; Azure DevOps : Work items read and write) ; un refus renvoie `tracker_write_denied`, `comment_error` ou, pour une source sans commentaires, `comment_unsupported`. Le modèle de chaque génération est vérifié comme au lancement (`invalid_model`, `model_unsupported`). Statuts : `generating`, `draft`, `validated`, `obsolete`, `failed`. Une génération occupe une place d’agent (`max_concurrent_agents`) : sans place libre, l’erreur `agents_busy` est renvoyée.

## Exécutions

- Pour lancer un [workflow hybride](CONFIGURATION.md#workflows-hybrides), utilisez `approve` avec `workflow_id` et omettez `model`. Les identifiants disponibles figurent dans `GET /state` sous `workflows`. Le détail `GET /runs/{id}` inclut les étapes dans `steps`.
- `POST /runs/{id}/open-worktree` ouvre le dossier local dans la cible demandée (`folder`, `zed`, `vscode`).
- `GET /runs/{id}/worktree-status` indique si le diff est obsolète (`stale`) sans modifier les exports.
- `POST /runs/{id}/refresh-worktree` actualise les exports de la dernière exécution locale terminée du ticket. La réponse indique si le contenu ou le commit a changé (`changed`).
- `GET /runs/{id}/diff`, `/runs/{id}/artifacts/{filename}` : diff et exports limités aux noms connus.
- `POST /runs/{id}/pull-request` : publie le dernier run d’un ticket GitHub en attente de revue ou validé, en mode local : commit des changements restants, push de la branche de tâche avec le secret de publication (en-tête HTTP passé par l’environnement, aides d’identification de l’utilisateur désactivées, hooks désactivés), puis création ou reprise de la PR. Renvoie le run avec `pull_request` (`url`, `number`, `branch`, `base`, `head_sha`, `published_at`).
- `GET /issues/{id}/sessions` : sessions ACP historiques (dernière d’abord), cibles compatibles et motif d’indisponibilité.
- `POST /runs/{id}/resume-session` : `{target: "vscode" | "zed" | "zed_terminal" | "claude_code" | "acp_id"}` ; ajoutez `step_id` pour une session de workflow. Identifiant exact, métadonnées et instructions ou commande prête à copier. `zed_terminal` ouvre Zed et un terminal de reprise Claude séparé. Les contrôles de propriété du worktree sont ceux d’`open-worktree`.

## Configuration

- `GET /sources`, `PATCH /sources/{id}`, `GET /workflow-prompts`.
- `GET /profiles/{id}/authentication` et `GET /sources/{id}/authentication` pour le [diagnostic de connexion](AGENTS-ACP.md#connexion-des-agents).
- `POST /microsoft/login` et `POST /microsoft/login/{login_id}` pour Microsoft 365.
- `POST /sources/excel/preview`, `POST /sources/excel/agent` et `POST /sources/excel/columns` pour le [classeur local](MICROSOFT.md#excel-local).
- `GET /profiles/{id}/models` et `GET /sources/{id}/models` (profil de la source), `?refresh=true` pour redemander à l’agent : `models` (`id`, `name`, `declared`, `announced`), `default_model`, `agent_default`, `selection` (`argument`, `acp`, `none` ou `unknown` tant que l’agent n’a pas été découvert), `discovered_at`, `error`.
- `PUT /settings`, `POST /secrets` (écriture seule), `POST /doctor`.
- `GET /secrets` : noms des secrets enregistrés par l’application ou référencés par une source, présence dans le coffre et sources qui les utilisent ; `GET /secrets/{nom}` : présence d’un nom. Aucune valeur n’est renvoyée.
- `POST /sources/check` et `POST /sources` : ajout guidé d’une source (`id`, `kind`, `repository` local, `base_ref`, `agent`, `token_name`, `token?`, `provider`, `active_states`, `terminal_states`, `active_filter`, `auto_approve_labels?`). La vérification utilise le token saisi sans l’enregistrer. La création vérifie le dépôt local et la branche de base, enregistre le token, écrit `<data-dir>/workflows/<id>.md`, puis enregistre la source. Le champ `agent` accepte les identifiants de `profiles[]` (par exemple `codex`) et les profils intégrés. Un profil existant est toujours réutilisé. Seuls les profils intégrés manquants sont créés automatiquement. Les états sont déduits pour GitHub et GitLab, à fournir pour Azure DevOps.
- `POST /doctor` ajoute, pour chaque source, une vérification non bloquante « ticket creation » : le token peut-il créer des tickets, et le compte assigner et étiqueter.
- `GET /connections/{source-id}/boards` : identité et découverte des boards.

---

[Architecture et décisions](ARCHITECTURE.md) · [Sommaire](README.md) · [Tests et distribution Windows](DEVELOPPEMENT.md)
