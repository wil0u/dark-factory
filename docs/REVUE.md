# Relire, corriger et publier

[Accueil](../README.md) · [Documentation](README.md) · Utiliser Dark Factory

Commencez par lire le rapport et les résultats des validations, puis examinez le diff. Une exécution terminée peut contenir des tests en échec.

Le détail du ticket (onglets Résultat et Diff) regroupe les actions de fin d’exécution :

| Élément | Rôle |
|---|---|
| **Statut « Résultat validé — … »** | Indique si le résultat validé est encore local (« branche locale, pas encore publiée ») ou publié (« PR #n ouverte vers `dev` »). |
| **Nom de branche** `dark-factory/…` | Branche de la tâche dans le dépôt local ; c’est elle que la PR publie. |
| **Exporter le patch** (`changes.patch`) | Toutes les modifications depuis le commit de départ, commitées ou non. À relire ou appliquer ailleurs avec `git apply`. |
| **Exporter les commits** (`changes.bundle`) | Les commits de la branche avec leur historique, récupérables dans un autre clone avec `git fetch changes.bundle <branche>`, sans passer par GitHub. |
| **Créer la PR** | GitHub uniquement : commit des changements restants, push de la branche, ouverture de la PR vers la branche de base. Voir [Publier une pull request](#publier-une-pull-request). |
| **Mettre à jour la PR** | Après une correction : pousse les nouveaux commits sur la même branche, donc la même PR. |
| **Corriger** puis **Demander une correction** | L’agent reprend le même worktree et la même branche avec votre consigne, sans repartir de zéro. Il reçoit l’historique des exécutions précédentes : ses rapports, vos corrections antérieures, les fichiers modifiés et les validations en échec. Relire ensuite le nouveau diff, puis mettre à jour la PR. |
| **Valider localement** | Enregistre la relecture sans rien publier (sources GitLab et Azure DevOps, ou publication manuelle). Publier une PR valide aussi le ticket. |

## Après une modification dans l’éditeur

Dans **Mes tickets** et **Exécutions**, ouvrez le menu **Ouvrir le worktree** puis choisissez **Ouvrir le dossier** pour afficher le worktree dans l’explorateur du système. Vous pouvez aussi copier son chemin ou l’ouvrir dans **VS Code** ou **Zed** si l’application est détectée. Sous macOS et Linux, rendez la commande `code`, `zed` ou `zeditor` accessible dans le PATH de Dark Factory. L’éditeur ouvre les fichiers actuels, sans reprendre la conversation ACP. Une modification manuelle peut affecter le travail en cours et la prochaine publication.

```mermaid
flowchart TD
  A["Retour dans Dark Factory"] --> B{"Worktree modifié ?"}
  B -->|Non| V["Relire le diff et les tests"]
  B -->|Oui| W["Bandeau orange · exports inchangés"]
  W -->|Actualiser le diff| R["Nouveaux exports"]
  R --> T["Relancer les tests concernés"]
  T --> V
  V --> D["Valider ou publier"]
  style W fill:#fef3c7,stroke:#d97706,color:#78350f
  style D fill:#dcfce7,stroke:#15803d,color:#14532d
```

À la sélection du ticket et au retour au premier plan, Dark Factory compare en arrière-plan le worktree local au dernier export. Si le diff est obsolète, un bandeau orange indique « Le worktree a été modifié ». Les exports restent inchangés jusqu’au clic sur **Actualiser le diff** sur la fiche du ticket. Dark Factory recalcule le patch et la liste des fichiers depuis la base de départ, y compris les fichiers non suivis que Git n’ignore pas. Le bundle contient les commits. L’index de travail reste intact. Si le contenu ou le commit de tête a changé, une validation précédente repasse en attente de relecture. Le rapport et les tests restent ceux de l’exécution initiale.

La validation locale et la publication d’une PR vérifient que le worktree correspond encore au dernier export. En cas de divergence ou pour une ancienne exécution sans empreintes Git, actualisez le diff et relisez-le avant de réessayer.

Pour retrouver la conversation de l’agent, utilisez la [reprise de session](SESSIONS.md). Ouvrir le dossier seul ne charge aucun historique.

<details>
<summary>Voir les actions du worktree</summary>

![Ouverture du dossier de la tâche depuis son résultat](ouvrir-worktree.png)

</details>

## Exporter le résultat

Pour appliquer le patch dans une branche de revue propre, partez du commit de base. Le patch inclut aussi le contenu des commits de la tâche. Si vous avez déjà récupéré ces commits via le bundle, appliquer le patch entier risque de dupliquer les changements.

```bash
git apply --check /path/to/changes.patch
git apply /path/to/changes.patch
```

Le worktree reste disponible pendant la revue, les reprises et les corrections. Quand le ticket passe dans un état terminal du workflow, les exports sont actualisés puis le worktree est retiré ; sa branche et les exports sont conservés. Un échec d’export diffère le nettoyage. Voir [git worktree](https://git-scm.com/docs/git-worktree).

## Publier une pull request

Pour une source GitHub, une exécution terminée en mode local propose **Créer la PR** dans le détail du ticket, avec confirmation. L’application, pas l’agent :

1. commite les changements non commités du worktree avec votre identité Git (`user.name`, `user.email`) et le message `<titre> (#<numéro>)` ;
2. pousse la branche de la tâche (`dark-factory/…`) sur le dépôt GitHub avec le token de la source ; vos identifiants Git enregistrés ne sont pas utilisés ;
3. ouvre une pull request vers la branche de base, avec le compte rendu de l’agent et `Closes #<numéro>`, ou reprend celle déjà ouverte pour cette branche.

Après une correction, **Mettre à jour la PR** pousse les nouveaux commits sur la même branche. Le ticket passe en « validé » et son statut affiche le numéro de la PR. Un worktree déjà nettoyé ne peut plus être publié. Une tâche qui modifie `.github/workflows/` est refusée sans le droit Workflows : la publier à la main (voir [Publication manuelle](#publication-manuelle)).

Permissions du token *fine-grained*, limité au seul dépôt :

| Permission | Niveau | Usage |
|---|---|---|
| Issues | Read-only | lire les issues |
| Contents | Read and write | pousser la branche de la tâche |
| Pull requests | Read and write | créer ou retrouver la PR |
| Metadata | Read-only | ajoutée automatiquement |
| Workflows | Read and write, à éviter | nécessaire seulement si une tâche modifie `.github/workflows/` ; sans elle, GitHub refuse ce push et l’erreur l’indique |

Pour séparer lecture et publication, `provider.publish_token_ref` désigne un second secret utilisé uniquement pour publier ; par défaut, `token_ref` sert aux deux.

## Publication manuelle

Depuis le worktree, vérifiez `git status` et commitez les changements que vous souhaitez publier. Un push ne transmet que les commits. Adaptez `dev` à la branche cible et relisez notamment tout changement dans `.github/workflows/`.

```bash
cd "<chemin du worktree>"
git push -u origin HEAD
gh pr create --base dev --title "<titre>" --body "Closes #<numéro>"
```

L’application ne connaît pas une PR publiée ainsi : **Mettre à jour la PR** n’apparaît pas, poussez les corrections de la même façon.

---

[Tickets et plans](TICKETS.md) · [Sommaire](README.md) · [Reprendre une session ACP](SESSIONS.md)
