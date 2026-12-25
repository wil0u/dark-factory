# Agents ACP et isolation

[Accueil](../README.md) · [Documentation](README.md) · Configurer un projet

Un profil indique comment lancer l’agent. La source choisit le profil par défaut. Une [règle par tag](AUTOMATISATION.md) peut en choisir un autre, avec ses propres [outils MCP](MCP.md).

[Connexion](#connexion-des-agents) · [Modèle](#choix-du-modèle) · [Prompt](#prompt-des-profils-acp) · [Isolation](#isolation)

| Profil | Exécutable | Statut |
|---|---|---|
| dcode | `dcode --acp` | Profil par défaut, installation locale ou image Python 3.14 dédiée |
| Claude | `claude-agent-acp` | Adaptateur externe, connexion locale ou clé Anthropic |
| Antigravity (Gemini) | `agy acp` | CLI Antigravity locale (`agy acp --login`), utilise les modèles Gemini du compte Antigravity |
| Pi | `pi-acp` | Expérimental, versions verrouillées dans l’image |
| Personnalisé | Commande et arguments configurables | Exécutable local ; pour Podman, image Linux avec Python 3, Git et Bash |

## Connexion des agents

Le diagnostic distingue la présence de l’exécutable et la connexion de l’agent.
Pour Claude ACP local, il interroge le CLI fourni avec l’adaptateur via
`--cli auth status --json`, avec le même environnement et les mêmes secrets que
les exécutions. Aucun prompt ni appel au modèle n’est envoyé. Un profil utilisé
dont la connexion manque rend le diagnostic non prêt ; un profil inutilisé ne
bloque pas les autres sources. Une vérification indisponible ou un autre agent
est explicitement indiqué comme « connexion non vérifiée », sans certifier sa connexion.
Le statut du CLI ne garantit pas les droits, le quota ou la disponibilité du service distant.

Lorsqu’un ticket ou un plan échoue avec `agent_auth_required`, l’interface affiche
une aide en français. Pour une commande Claude ACP reconnue, elle propose la
commande de connexion correspondant au profil (y compris les chemins Windows),
un bouton pour la copier et **Vérifier la connexion**. L’utilisateur effectue
la connexion dans son terminal et son navigateur, puis relance explicitement
le ticket ou le plan. L’application ne collecte pas ses identifiants et ne lance
pas une connexion ou une tâche automatiquement.

Les vérifications sont accessibles via `GET /api/v1/profiles/{id}/authentication`
et `GET /api/v1/sources/{id}/authentication`, avec la session locale habituelle.
Elles renvoient uniquement le statut (`authenticated`, `required`, `unknown`,
`missing_secret`), le profil, un message, la date de vérification et, si connue,
la commande de connexion ; aucune sortie brute du CLI ni donnée de compte.
En mode Podman, le diagnostic de connexion sur l’hôte n’est pas utilisé : il
faut vérifier les identifiants dans l’environnement isolé.

## Choix du modèle

Le modèle se choisit au lancement, à la reprise et à la correction (sélecteur « Modèle » de la fiche ticket). Sans choix, l’exécution utilise `default_model` du profil (réglable dans la carte de la source, « Modèle par défaut »), sinon le modèle par défaut de l’agent. Une reprise ou une correction garde le modèle de l’exécution précédente, sauf choix contraire.

Un plan a ses propres modèles, distincts de celui de l’implémentation : par exemple un modèle fort pour planifier et un modèle rapide pour coder. Le sélecteur « Modèle du plan » choisit celui de la génération, et une révision garde celui de la génération précédente sauf choix contraire. « Modèle d’implémentation » choisit celui de l’exécution lancée avec le plan. Chaque version du plan garde le modèle qui l’a écrite (aucun pour une version écrite à la main).

Deux façons de transmettre le modèle à l’agent :

- **Par la ligne de commande** : si le profil déclare `model_arg`, ces arguments, où `{model}` est remplacé, sont ajoutés à la fin de `command`. Exemple dcode : `"command": ["dcode", "--acp"], "model_arg": ["--model", "{model}"], "models": ["anthropic:claude-sonnet-5"]`. Retirer alors `--model` de `command`.
- **Par ACP** : sinon, Dark Factory lit l’option de session de catégorie `model` que l’agent annonce (`claude-agent-acp` notamment) et la règle avec `session/set_config_option`, sans changer la commande.

La liste proposée réunit `models` et les modèles annoncés par l’agent. Ces derniers sont découverts en ouvrant une session sans prompt (modes local et démo), puis mis en cache jusqu’à ce que la commande du profil change ; chaque exécution met aussi le cache à jour, ce qui est la seule découverte possible en mode Podman. Le bouton ⟳ du sélecteur redemande la liste.

Un modèle impossible à transmettre est refusé avant le lancement avec `model_unsupported` : pas de `model_arg` et un agent qui n’annonce pas d’option `model`, ou un modèle absent de la liste annoncée. Si l’agent n’a pas encore été découvert, le lancement le découvre d’abord (modes local et démo). En mode Podman, faute de découverte possible, la vérification a lieu au démarrage de la session et l’exécution échoue avec la même erreur. Les noms de modèles n’acceptent que lettres, chiffres et `. _ : / @ + -` (`invalid_model`).

Le modèle fait partie de l’accord : il est enregistré dans l’exécution (`model`), entre dans l’empreinte du profil vérifiée avant le lancement, et figure dans le journal (`model_selected`). Changer de modèle demande un nouveau lancement, une reprise ou une correction ; une exécution en file garde le sien.

## Prompt des profils ACP

Dans **Configuration → Agents et exécution**, ouvrez le prompt d’un workflow pour le consulter ou le copier dans le profil. Le champ `profiles[].prompt` remplace le modèle Liquid de la source pour le premier tour d’une exécution et pour le texte de la tâche en planification. Il accepte `issue`, `attempt` et `plan`. Videz le champ pour réutiliser le prompt de chaque source.

## Isolation

| Mode | À préparer | Espace de travail |
| --- | --- | --- |
| Local par défaut | Git, agent installé, Bash pour les hooks | Branche et worktree dédiés, historique partagé |
| Podman | Image Linux avec agent et clés API | Clone séparé et conteneur par tentative |

Les modifications non commitées dans le clone principal ne sont pas copiées dans un nouveau worktree. Les connexions du poste ne sont pas copiées dans Podman.

Le mode local exécute les commandes du profil sur le poste, avec un environnement filtré et les secrets du profil. Les demandes ACP `allow_once` sont accordées et journalisées pour la tâche acceptée. Les accès fichiers délégués sont limités au worktree ; les commandes natives disposent des droits de l’utilisateur. Les worktrees séparent les fichiers et branches, sans constituer une sandbox. Les processus descendants sont arrêtés avant la collecte et lors d’une annulation, avec des Job Objects sous Windows et des groupes de processus sous Linux.

Le mode isolé utilise Podman rootless sous Linux, ou dans WSL 2 sous Windows : conteneur par tentative, capacités supprimées, racine en lecture seule, limites mémoire/CPU/processus et environnement filtré. Les demandes `allow_once` y sont également accordées ; la démo les refuse. Un runtime isolé non opérationnel bloque ce mode sans basculer implicitement en local. Le réseau sortant reste disponible pour les modèles et les dépendances.

Le mode local permet de travailler sur les projets Windows natifs. Le mode Podman exige des projets exécutables sous Linux. WSL/Podman partage le noyau Linux de sa VM et ne constitue pas une micro-VM par ticket.

Pour l’isolation optionnelle, choisir **Isolé — Podman** (`execution_mode: "podman"`). Sous Windows, préparer la distribution **DarkFactory** avec `scripts/bootstrap-wsl.ps1`, puis construire les images avec `scripts/build-images.sh dcode` dans cette distribution sous l’utilisateur `darkfactory`. Sous Linux, utiliser Podman rootless. L’image est résolue en identifiant immuable lors de l’acceptation, sans téléchargement implicite au lancement.

Chaque tâche locale utilise une branche `dark-factory/<namespace>/<clé-unique>` et un worktree sous `<data-dir>/worktrees/<identité-dépôt>/<clé-unique>`. Les fichiers sont séparés, l’historique Git est partagé. Les reprises et corrections gardent leur worktree, leur branche et leur baseline. À la clôture du ticket, le worktree est retiré après actualisation des exports ; branche et exports restent disponibles. La validation locale seule ne déclenche pas ce nettoyage.

Chaque exécution conserve son `execution_mode`. Les anciennes exécutions réelles sans ce champ appartiennent à Podman ; elles ne sont pas converties en worktrees. Après changement de mode, utiliser « Nouveau lancement dans le mode actuel » : les résultats historiques restent accessibles. Les accords en file devenus incompatibles sont invalidés avant lancement.

Après un changement externe, [actualisez le diff](REVUE.md#après-une-modification-dans-léditeur) avant de valider.

---

[Excel et SharePoint](MICROSOFT.md) · [Sommaire](README.md) · [Démarrage automatique par tags](AUTOMATISATION.md)
