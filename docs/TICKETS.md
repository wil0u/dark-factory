# Tickets et plans

[Accueil](../README.md) · [Documentation](README.md) · Utiliser Dark Factory

## Retrouver un ticket

Dans **Mes tickets**, combinez le statut avec **Source** (le board configuré) et **Dépôt** (le dossier Git local).
Les compteurs suivent la source et le dépôt choisis. Si deux dépôts ont le même nom, leur chemin permet de les distinguer.
Un ticket suivi par plusieurs sources apparaît une seule fois. **Réinitialiser** rétablit la vue personnelle.

Cochez **Inclure les tickets des autres et les tickets non assignés** pour voir aussi les autres tickets actifs des boards configurés. Ils restent en lecture seule et ne comptent pas parmi les tickets à examiner. Sur un ticket libre, **M’attribuer** demande au tracker de vous l’assigner. Si plusieurs sources le proposent, choisissez d’abord la source. Une fois l’attribution confirmée, le ticket rejoint votre liste personnelle. Le lancement reste soumis aux règles du workflow et aux règles de démarrage.

Les descriptions Azure DevOps conservent leurs listes, tableaux et extraits de code. Les images et autres ressources distantes ne sont pas chargées. Le lien **Ouvrir le ticket** donne accès à la description originale.

Le menu **Thème** en haut de page suit par défaut le réglage du système. Choisissez **Clair** ou **Sombre** pour conserver le même thème sur tous les écrans, même après redémarrage.

Sur ordinateur, le bouton de menu masque ou réaffiche la navigation. Dans **Mes tickets**, **Plans** et **Exécutions**, faites glisser le séparateur ou placez le focus dessus et utilisez les flèches gauche et droite. Les trois boutons de disposition affichent la liste seule, les deux panneaux ou le détail seul. La vue partagée retrouve la largeur choisie pour chaque écran, même après redémarrage.

<details>
<summary>Exemple de revue d’un ticket Azure DevOps (données fictives)</summary>

![Vue des tickets avec filtres, panneaux réglables et description mise en forme](tickets-apres.png)

[Comparer avec l’ancienne présentation](tickets-avant.png)

</details>

## Choisir les tickets à lancer

Sur GitHub, réservez le label `dark-factory` aux tâches bien délimitées et indiquez `active_labels: [dark-factory]` dans le fournisseur du workflow. Sans filtre, toutes les issues ouvertes qui vous sont assignées peuvent être proposées. GitLab et Azure DevOps utilisent `active_columns`.

Les labels lançables se choisissent dans le formulaire **Ajouter une source**. Pour une source existante, modifier `active_labels` dans son `WORKFLOW.md`, dont le chemin figure dans **Sources connectées** : le changement est pris en compte au cycle suivant, sans redémarrage. Les types d’issue GitHub (`Task`, `Bug`, `Feature`) ne sont pas filtrés : un type décrit la nature d’un ticket, pas son aptitude à être confié à un agent.

`tracker.required_labels` reste disponible pour exiger plusieurs labels à la fois.

Par défaut, cliquez sur **Accepter** pour démarrer. Les [règles par tag](AUTOMATISATION.md) peuvent autoriser des lancements sans clic.

## Créer un ticket depuis l’interface

**Nouveau ticket**, en haut de Mes tickets, crée une issue (GitHub, GitLab) ou un work item (Azure DevOps) sur la source choisie : titre, description en Markdown (la consigne de l’agent) et labels. Le ticket est assigné à vous ; le label lançable de la source est ajouté s’il manque. Il apparaît aussitôt dans la liste, à examiner si aucune règle automatique ne s’applique. **Lancer directement** vaut accord : l’agent démarre dès la création.

Le token doit avoir les droits en écriture (voir les [sources](SOURCES.md)). **Lancer le diagnostic**, dans Configuration, vérifie pour chaque source que la création est possible, sans rien créer. Si le fournisseur ignore l’assignation ou les labels (droits insuffisants), le ticket est créé mais l’interface indique pourquoi il n’est pas lançable.

## Planifier avant de coder

```mermaid
flowchart LR
  T["Ticket"] --> B["Brouillon"]
  B -->|Modifier ou réviser| B
  B -->|Valider| V["Version validée"]
  V -->|Implémenter| E["Exécution"]
  V -->|Titre ou description modifiés| O["Plan obsolète"]
  O -->|Réviser| B
  style V fill:#dcfce7,stroke:#15803d,color:#14532d
  style O fill:#fef3c7,stroke:#d97706,color:#78350f
```

**Générer un plan** demande à l’agent d’analyser le ticket dans un espace jetable. Le client ACP refuse les écritures de fichiers déléguées. Les commandes natives locales gardent vos droits. Dans **Plans**, vous pouvez ensuite

- relire le plan, le **modifier** à la main (éditeur Markdown avec aperçu) ou **demander une révision** à l’agent avec vos commentaires ;
- comparer les versions dans **Historique** ;
- **valider** le plan, puis **Implémenter avec ce plan** (aussi depuis la fiche du ticket) ;
- **publier** le plan en commentaire sur le ticket, pour que l’équipe le lise dans le tracker.

Quand Claude demande **Approve Plan**, Dark Factory conserve le plan reçu comme brouillon et refuse de quitter le mode lecture seule. Vous pouvez relire et valider ce brouillon dans **Plans**. Pour démarrer manuellement, l’action **Implémenter avec ce plan** lance le travail avec cette version.

Chaque étape a son modèle : « Modèle du plan » pour la génération et les révisions, « Modèle d’implémentation » pour l’exécution, par exemple un modèle fort pour planifier et un modèle rapide pour coder.

Le plan validé est transmis à l’agent dans le prompt (variable `{{ plan }}` du workflow, ou ajouté à la fin). Modifier le plan après le lancement rend l’exécution caduque ; modifier le titre ou la description du ticket rend le plan obsolète. Une génération occupe une place d’agent, comme une exécution.

<details>
<summary>Voir un brouillon dans Plans</summary>

![Brouillon de plan avant validation](plan-brouillon.png)

</details>

## Suivre une exécution

- Double acceptation : une seule tentative en file/en cours pour le ticket.
- Changement du ticket ou de sa configuration avant lancement : accord devenu caduc.
- Erreur transitoire : reprise avec backoff exponentiel plafonné, tant que l’accord reste valide.
- Perte d’assignation ou d’éligibilité : annulation et conservation des résultats récupérables.
- Redémarrage : les tentatives précédemment actives/en file demandent une reprise explicite.
- Ticket clos dans le board (état terminal du workflow, par exemple issue fermée au merge de sa PR) : statut **Terminé**, quel que soit le statut précédent ; une tâche encore active est d’abord annulée. Rouvert, il redevient **À examiner**.
- Fin normale : le mode desktop `local_review` arrête les relances jusqu’à une décision humaine. Cela ne garantit pas la réussite fonctionnelle.

---

[Du clonage au premier ticket](DEMARRAGE.md) · [Sommaire](README.md) · [Relire, corriger et publier](REVUE.md)
