# Connecter une source

[Accueil](../README.md) · [Documentation](README.md) · Configurer un projet

Une source relie des tickets à un dépôt Git local, une branche de base et un profil d’agent. Dans **Configuration → Ajouter une source**, choisissez le fournisseur puis vérifiez la connexion avant d’enregistrer.

| Origine des tickets | Accès et périmètre | Exemple de workflow |
| --- | --- | --- |
| [GitHub](#github) | Issues du dépôt, filtrées par labels | [GitHub](../examples/github-WORKFLOW.md) |
| [GitLab](#gitlab) | Board de projet, colonnes par labels | [GitLab](../examples/gitlab-WORKFLOW.md) |
| [Azure DevOps](#azure-devops) | Board d’équipe, états et colonnes | [Azure](../examples/azure-WORKFLOW.md) |
| [Excel ou SharePoint](MICROSOFT.md) | Compte Microsoft 365 et application Entra | `m365_excel`, `m365_list` |
| [Fichier Excel local](MICROSOFT.md#excel-local) | Classeur sur disque, sans jeton | `excel_file` |

Utilisez un jeton distinct par source et limitez ses droits aux actions prévues. La création, l’attribution, les commentaires et le retrait des tags nécessitent des droits d’écriture. La [publication GitHub](REVUE.md#publier-une-pull-request) peut utiliser un secret séparé.

## Branche de base

Choisissez la branche cible des pull requests du dépôt (voir son `CONTRIBUTING.md`), souvent sa branche par défaut. Évitez une branche de production. Avec `HEAD`, la source suit la branche actuellement extraite dans le clone local.

Écrivez le nom exactement, casse comprise (`dev`, pas `Dev`). macOS et Windows ignorent la casse des fichiers, Git la distingue. Une référence mal écrite peut cesser d’être trouvée après un `git gc`. Le formulaire refuse un nom dont seule la casse diffère d’une branche existante et indique le bon. Le diagnostic signale une source déjà configurée ainsi.

Avant de créer un espace de travail pour un plan ou une nouvelle implémentation, Dark Factory lance un `git fetch` ciblé sur la branche distante suivie, par exemple `origin/main`. Vous pouvez aussi configurer cette référence directement. En l’absence de suivi configuré, une branche locale utilise la branche correspondante d’`origin` si sa référence de suivi existe déjà. Le fetch laisse la branche locale et les fichiers du clone intacts. En cas d’échec du fetch, l’agent ne démarre pas.

Une branche purement locale, un tag ou un SHA sont résolus localement. Les reprises et corrections conservent le commit de départ de l’exécution.

## GitHub

`kind: github`. Clés requises de `provider` : `repository` (`propriétaire/nom`), `token_ref`. Options : `publish_token_ref` (secret utilisé pour pousser la branche et créer la PR ; défaut : `token_ref`), `url` (défaut `https://api.github.com` ; pour GitHub Enterprise Server, `https://<hôte>/api/v3`), `active_labels` (labels rendant un ticket lançable ; liste vide = tous). Recommandé : un label dédié, par exemple `dark-factory`, pour ne confier à l’agent que les issues choisies explicitement.

Source : les issues d’un dépôt, sans board GitHub Projects en V1. Les pull requests renvoyées par l’API issues sont ignorées. États acceptés : `open`, `closed`.

Token *fine-grained* limité au dépôt, permission **Issues : lecture**, ou **lecture et écriture** pour créer des tickets, se les attribuer ou publier un plan (les métadonnées sont incluses). Pour publier les PR depuis l’application, accordez **Contents** et **Pull requests** en lecture et écriture. Un token *classic* doit avoir `repo` pour un dépôt privé. Le compte doit avoir au moins le rôle Write pour que GitHub accepte les labels et l’assignation d’une nouvelle issue. L’identité provient de `/user`.

Pagination de 100 par page via l’en-tête `Link`, limitée à l’hôte configuré ; échec atomique si une page échoue. `id=gh:<hash-instance>:<repository-id>:<numéro>` ; `native_ref` conserve dépôt, identifiant du dépôt et numéro. Le lancement exige que l’utilisateur authentifié fasse partie des assignés. La relecture par ID interroge chaque issue : une issue supprimée ou transférée (404, 410, 301) est traitée comme disparue. Un `403` avec `x-ratelimit-remaining: 0` est un dépassement de quota, réessayé après `x-ratelimit-reset`.

Création : `POST /repos/{o}/{r}/issues`, assignée à l’utilisateur du token ; le premier label de `active_labels` est ajouté si aucun label saisi n’en fait partie, pour que le ticket soit lançable. Le diagnostic envoie une création sans titre, que GitHub refuse après le contrôle des droits : un `422` prouve l’accès en écriture sans rien créer.

- [Issues API](https://docs.github.com/en/rest/issues/issues)
- [Pagination](https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api)
- [Limites de débit](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)

## GitLab

`kind: gitlab`. Clés requises : `url`, `project` (path `groupe/projet` ou ID), `board_id`, `token_ref`. Option : `active_columns` (labels des colonnes ; liste vide = toutes).

Token personnel avec accès de lecture API/profil (`read_api`/`read_user` selon l’instance) ; scope `api` et au moins le rôle Planner sur le projet pour créer des tickets (sinon GitLab ignore labels et assignation). L’identité vient de `/api/v4/user`. États acceptés : `opened`, `closed`. Les labels des colonnes ne sont pas des états. Le scope du board conserve labels, milestone, assignee et poids ; les boards à filtre d’itération ou colonnes de statut ne sont pas pris en charge en V1 et sont refusés explicitement. Les boards de groupe ne sont pas pris en charge.

Pagination REST de 100 par page, échec atomique si une page échoue. `id=gl:<hash-instance>:<project-id>:<iid>` ; `native_ref` conserve projet/IID/board. Les assignations multiples sont acceptées si l’utilisateur courant en fait partie. La priorité est inconnue (`null`) ; les labels sont normalisés. Le flag de blocage fourni par l’API est respecté quand il existe.

Création : `POST /projects/:id/issues`, assignée à l’utilisateur du token, avec les labels saisis, ceux du filtre du board, le premier label de `active_columns` si aucun n’y figure, ainsi que la milestone et le poids du board : le ticket entre dans le périmètre du board et devient lançable. Le diagnostic lit les scopes du token (`/personal_access_tokens/self`) et le niveau d’accès au projet.

- [Boards API](https://docs.gitlab.com/api/boards/)
- [Issues API](https://docs.gitlab.com/api/issues/)
- [Scopes des tokens](https://docs.gitlab.com/security/tokens/access_token_scopes/)

## Azure DevOps

`kind: azure_devops`. Clés requises de `provider` : `url` (URL d’organisation), `project`, `team`, `board_id`, `backlog_id`, `token_ref`. Option : `active_columns` (noms natifs de colonnes ; liste vide = toutes). Pour les tickets créés depuis l’interface : `work_item_type` (défaut : premier type du backlog), `area_path` (défaut : zone par défaut de l’équipe), `iteration_path` (défaut : celle choisie par Azure DevOps).

Token personnel de l’utilisateur, permission de lecture des work items/boards (`vso.work`) ; **lecture et écriture** (`vso.work_write`) pour créer des tickets. L’identité provient de `connectionData.authorizedUser`. Le périmètre combine les area paths d’équipe, les types du backlog et les colonnes du board. Les états sont ceux des work items, distincts des colonnes. Ils doivent être configurés pour le process utilisé.

Le backlog produit (`Microsoft.RequirementCategory`) inclut par défaut les tickets `Bug` même si [l’équipe Azure les suit séparément](https://learn.microsoft.com/en-us/azure/devops/organizations/settings/show-bugs-on-backlog?view=azure-devops). Les filtres de projet, de zone, d’état et de colonne continuent de s’appliquer. Si la description est vide, Dark Factory affiche les étapes de reproduction. Pour conserver strictement les types du backlog, définissez `tracker.provider.include_bugs: false` dans le workflow. Sur un autre backlog, `true` ajoute explicitement les bugs.

Lecture WIQL paginée par identifiant croissant, puis batches de 200 maximum. `id=ado:<hash-instance>:<work-item-id>`, identifiant humain qualifié et `native_ref` avec projet, work item et colonne. Les tags sont séparés par `;`, normalisés en minuscules ; la priorité native est conservée. Le lancement exige l’assignation à l’identité authentifiée et les colonnes configurées. Les relations de blocage complexes ne sont pas reconstruites : utiliser des labels/états d’éligibilité explicites.

Création : `POST {projet}/_apis/wit/workitems/${type}` en JSON-Patch, avec titre, zone, itération, tags et `System.AssignedTo` (nom unique du compte du token). La description Markdown est échappée en HTML, retours à la ligne compris ; elle n’est pas interprétée. Le work item démarre dans l’état initial du process : si celui-ci ne figure pas dans `active_states`, il faut le déplacer sur le board avant de le lancer. Le diagnostic valide une création avec `validateOnly=true`, sans rien enregistrer.

- [REST WIQL 7.1](https://learn.microsoft.com/en-us/rest/api/azure/devops/wit/wiql/query-by-wiql?view=azure-devops-rest-7.1)
- [Lecture par lots](https://learn.microsoft.com/en-us/rest/api/azure/devops/wit/work-items/get-work-items-batch?view=azure-devops-rest-7.1)
- [Périmètre d’équipe](https://learn.microsoft.com/en-us/rest/api/azure/devops/work/teamfieldvalues/get?view=azure-devops-rest-7.1)

---

[Configuration et workflows](CONFIGURATION.md) · [Sommaire](README.md) · [Excel et SharePoint](MICROSOFT.md)
