# Adaptation de la spécification et validation

[Accueil](../README.md) · [Documentation](README.md) · Développer et intégrer

[SPEC.md](../SPEC.md) est conservé comme texte de référence. Cette implémentation est un **profil ACP + desktop avec validation humaine**, pas un client Codex app-server conforme à la section 10 d’origine.

| Partie | Comportement de cette V1 |
|---|---|
| Modèle de ticket / normalisation | `Issue`, identifiants opaques qualifiés, `native_ref`, labels, priorité et dispatchabilité par adaptateur |
| Workflow / configuration | YAML + Liquid strict, defaults, relecture régulière, dernière configuration valide et blocage des nouveaux dispatchs sur erreur |
| Orchestration | Autorité asyncio, claims, tri, concurrence, réconciliation, backoff, continuations en mode tracker |
| Workspaces / hooks | Worktree et branche par tâche en local, clones Podman optionnels, reprises et hooks Bash avec délais bornés |
| Agent | ACP v1 remplace intégralement Codex app-server ; fichiers/terminaux délégués au backend sélectionné |
| Sources | [GitHub, GitLab, Azure DevOps](SOURCES.md), [Excel et SharePoint](MICROSOFT.md). Les opérations disponibles dépendent du fournisseur. |
| Observabilité | Logs JSON avec rotation, journal d’événements borné, REST, SSE, tokens quand rapportés |
| Reprise | Accords et revue durables ; tentative interrompue à reprendre explicitement, conteneurs orphelins propres à l’instance nettoyés |
| Desktop | Front React embarqué dans pywebview ; build PyInstaller GUI + CLI ; WebView2 requis |

## Différences intentionnelles et limites

- Une acceptation humaine est obligatoire par défaut. L’opérateur peut activer en local, par source, un démarrage automatique sur des tags explicites ([règles par tag](AUTOMATISATION.md), désactivées par défaut) pour les tickets éligibles déjà présents ou à venir. `local_review` bloque les continuations après un résultat disponible ; `tracker_state` conserve une sémantique de continuation proche de la spec.
- Les noms de configuration/métriques Codex sont remplacés par des profils ACP. Une section `codex` provoque une erreur explicite plutôt qu’un lancement inattendu.
- Le stockage du workspace est géré par le backend sélectionné dans sa racine dédiée ; `workspace.root` et `server.port` du document d’origine ne pilotent pas ce backend. Le port se choisit par CLI (`--port`, défaut éphémère). Les autres clés inconnues sont tolérées pour compatibilité future. Le défaut `execution_mode: local` s’applique aussi aux anciennes configurations sans ce champ ; les anciennes exécutions Podman restent distinctes.
- La sélection du workflow suit les settings persistants ou le chemin CLI explicite. L’application desktop sans settings démarre vide ; elle ne charge pas implicitement un fichier du répertoire courant.
- Le nettoyage terminal vise les workspaces connus dans le journal local et disposant d’un export récupérable. Une suppression du journal ne déclenche pas l’effacement d’anciens répertoires inconnus.
- Pas de reprise durable garantie de la conversation ACP entre processus, ni de métriques de rate limit standardisées entre harnesses. Les limites de contexte ACP ne sont pas présentées comme des tokens facturés.
- Les connecteurs ne gèrent pas tous les modèles de boards, transitions, bloqueurs ou éditions des fournisseurs. Leurs périmètres exacts sont décrits dans le [guide des sources](SOURCES.md).
- L’interface de configuration V1 propose un sélecteur de mode synchronisé avec l’éditeur JSON, un coffre de secrets, la découverte des boards et le diagnostic. Le provisioning WSL et la construction des images optionnelles passent par les scripts fournis ; il n’y a pas d’assistant d’installation graphique automatique.
- Le serveur [MCP](MCP.md) lit le journal local. Les écritures possibles sur le fournisseur dépendent des options accordées. L’application peut aussi attribuer ou créer un ticket, commenter un plan et retirer les tags consommés.
- La [publication GitHub](REVUE.md#publier-une-pull-request) demande une confirmation en mode local.

## Ce que les tests prouvent

Les tests déterministes vérifient les templates stricts, le rechargement invalide, les clés de workspace, la lecture atomique/pagination/assignation des adaptateurs, l’acceptation idempotente, le parcours réel en ACP avec l’agent de démo, les artefacts, les changements de contexte, l’annulation, les reprises, la concurrence et le redémarrage. Les tests locaux lancent aussi deux vrais processus ACP déterministes sur des worktrees distincts du même dépôt, vérifient permissions, exports, index et répertoire principal inchangés, hooks, validations et nettoyage terminal. L’arrêt des descendants et un crash du service parent sont couverts sous Windows. Les serveurs MCP des profils sont vérifiés de bout en bout avec un vrai processus ACP qui enregistre ce que `session/new` reçoit : commande résolue, arguments, secrets résolus puis masqués, serveurs écartés signalés. Le serveur `dark-factory mcp` est testé en sous-processus (initialisation, appels, erreur de parsing, `--allow-write`) et le journal reste identique octet pour octet, y compris après `create_ticket` ; ses erreurs de tracker ne rapportent que le type d’exception. Le front teste les décisions, le sélecteur de mode et sa synchronisation JSON, le redémarrage d’une ancienne exécution dans le mode courant, les métadonnées de branche et les URL/HTML hostiles.

Les tests optionnels du paquet construit démarrent le CLI gelé avec un ticket de démonstration, vérifient son patch, font fonctionner le superviseur local gelé avec un agent ACP externe et vérifient le rendu de la fenêtre GUI masquée. Le test Podman optionnel vérifie le préflight rootless/cgroups ; il ne remplace pas un audit complet d’évasion du conteneur.

Les appels réels Azure DevOps/GitLab/LLM et l’installation WSL/Podman requièrent un environnement configuré. Ils ne sont jamais présentés comme validés par les fixtures ou la démonstration. Un poste Windows neuf sans Python/Node n’a pas été reproduit par les tests unitaires.

---

[Tests et distribution Windows](DEVELOPPEMENT.md) · [Sommaire](README.md)
