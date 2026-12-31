# Démarrage automatique par tags

[Accueil](../README.md) · [Documentation](README.md) · Configurer un projet

> [!WARNING]
> Enregistrer une règle peut lancer immédiatement un ticket existant. Vérifiez les tickets déjà étiquetés et les [droits du profil](MCP.md#écrire-sur-le-ticket-courant) avant de l’activer.

## Exemple de routage

Sur GitHub, gardez `dark-factory` comme label d’éligibilité. Utilisez deux autres labels comme déclencheurs. Pour un ticket éligible sans plan en attente, voici le résultat des règles ci-dessous.

```mermaid
flowchart TD
  T["Ticket éligible"] --> Q{"Tags présents"}
  Q -->|Aucun déclencheur| M["Décision manuelle"]
  Q -->|agent-ready| C["Profil par défaut · claude"]
  Q -->|review-ai| R["Profil reviewer"]
  Q -->|Les deux| X["Conflit de profils"]
  style X fill:#fef3c7,stroke:#d97706,color:#78350f
  style C fill:#dcfce7,stroke:#15803d,color:#14532d
  style R fill:#dcfce7,stroke:#15803d,color:#14532d
```

Extrait d’une entrée de `sources[]` avec deux profils distincts déjà configurés.

Dans **Configuration › Sources › Démarrage auto**, associer des tags libres aux profils déjà configurés. Une liste vide conserve le fonctionnement manuel. Les tickets déjà tagués et éligibles peuvent démarrer dès l’enregistrement.

```json
{
  "id": "mon-projet",
  "profile": "claude",
  "auto_launch_rules": [
    {"tag": "agent-ready", "profile": null},
    {"tag": "review-ai", "profile": "reviewer"}
  ]
}
```

`profile: null` utilise le workflow par défaut de la source, ou son profil si aucun workflow n’est sélectionné. `auto_approve_labels` et l’option CLI `--auto-approve-label` suivent également ce choix. L’éditeur migre vers `auto_launch_rules` en vidant l’ancienne liste et sans dupliquer les tags. Les anciennes empreintes d’approbation restent reconnues.

## Conditions de lancement

- Correspondance exacte, insensible à la casse et aux espaces périphériques ; pas de virgule ni de joker, 100 caractères par tag, 20 règles au maximum. Plusieurs tags vers un même profil produisent une seule exécution. Des profils différents bloquent le lancement avec une erreur explicite. Un profil absent est une erreur de configuration.
- Le ticket doit être assigné au compte de la source, visible, éligible et sans conflit de routage. Une décision **Ignorer** est conservée. Les limites de concurrence et les priorités s’appliquent normalement.
- Sur un ticket ayant un historique de plans, une règle automatique doit cibler un workflow dont chaque étape initiale est un `approval` inconditionnel. Ajoutez cet accord en tête, puis faites dépendre les premières étapes de cet accord. Sinon, lancez manuellement. Sans historique, les profils et workflows directs restent disponibles.
- Les tags ajoutés automatiquement par une source, ses colonnes GitLab actives, les labels du périmètre du board GitLab et `required_labels` ne peuvent pas servir de déclencheurs. Une configuration historique incompatible suspend son automatisation et affiche un avertissement, sans empêcher les actions manuelles.

## Retrait et nouvelles tentatives

- Les tags consommés sont enregistrés durablement dans la transaction SQLite qui met le run en file. Tant qu’un tag consommé est présent, aucun doublon n’est lancé, y compris après redémarrage. Retirer un déclencheur avant le démarrage rend l’accord caduc. Une annulation avant démarrage ne retire pas les tags.
- Après une fin définitive (succès, à revoir, échec, interruption), seuls les tags responsables sont retirés. Les retries internes les conservent. Au redémarrage, les runs interrompus ne sont pas relancés ; le retrait d’un run ayant démarré est réconcilié. Un échec du retrait conserve tous les résultats et ne réessaie que le retrait.
- Une absence confirmée des tags réarme le lancement : leur réajout volontaire permet un nouveau run avec une nouvelle branche, un nouveau worktree et une nouvelle session. Les résultats précédents restent disponibles.
- Les erreurs temporaires avant mise en file ont un délai exponentiel de 10 secondes à 5 minutes, au moins égal au délai demandé par le tracker. Les erreurs permanentes attendent un changement de contexte ou une action humaine. La raison et la prochaine tentative sont visibles ; les événements identiques sont dédupliqués. Un retrait refusé faute de permissions est réessayé toutes les 5 minutes.

En cas de refus Azure DevOps (HTTP 401 ou 403), vérifiez la validité du jeton, le droit `vso.work_write` et les permissions de modification du ticket. Si vous remplacez le jeton dans le coffre, l’application recharge la connexion au prochain passage. Le retrait reprend à l’échéance indiquée, sans relancer l’agent.

Le retrait demande les droits d’écriture : GitHub Issues, GitLab `api`, Azure DevOps Work items read and write. Les adaptateurs utilisent la [suppression individuelle GitHub](https://docs.github.com/en/rest/issues/labels#remove-a-label-from-an-issue), [`remove_labels` GitLab](https://docs.gitlab.com/api/issues/#update-an-issue) et un [PATCH Azure avec contrôle de révision](https://learn.microsoft.com/en-us/rest/api/azure/devops/wit/work-items/update?view=azure-devops-rest-7.1). Les autres tags sont préservés.

Chaque run conserve `profile_id`, `trigger`, `trigger_label` (compatibilité), `trigger_labels`, le modèle et la version du plan. Corrections, reprises internes, sélecteurs de modèles et diagnostics utilisent son profil effectif. Les événements `auto_approved`, `auto_approve_failed`, `auto_launch_tags_removed` et `auto_launch_tag_cleanup_failed` rendent le cycle observable. La configuration reste locale à SQLite. En mode local, les permissions ACP ponctuelles sont accordées automatiquement pour la tâche.

---

[Agents ACP et isolation](AGENTS-ACP.md) · [Sommaire](README.md) · [Serveurs et outils MCP](MCP.md)
