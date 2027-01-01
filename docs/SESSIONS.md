# Reprendre une session ACP

[Accueil](../README.md) · [Documentation](README.md) · Utiliser Dark Factory

Pour demander à Dark Factory de produire un nouveau résultat sur la même branche, cliquez sur **Corriger**, saisissez votre consigne puis choisissez **Demander une correction**. Pour poursuivre vous-même la conversation dans un éditeur ou un terminal, utilisez les options ci-dessous. Après une modification externe, [actualisez le diff](REVUE.md#après-une-modification-dans-léditeur).

## Choisir une cible

Dans les détails **Tickets** et **Exécutions**, dépliez **Reprendre la session ACP** pour choisir une session par date, agent, profil et résultat. Cette section apparaît uniquement si le ticket possède un historique de sessions. La dernière disponible est sélectionnée. Une reprise externe ne crée aucun run Dark Factory et ne modifie aucun résultat.

- **Reprendre dans VS Code** ouvre le worktree de la session Claude dans une nouvelle fenêtre, via un workspace temporaire créé hors du dépôt. La tâche automatique lance `claude --resume <id>` dans le terminal intégré, ou `claude-agent-acp --cli --resume <id>` si la commande `claude` est absente. La commande s’exécute une seule fois par workspace. Pour réessayer, utilisez de nouveau le bouton. Si VS Code affiche une demande, la [confiance du workspace](https://code.visualstudio.com/docs/editing/workspaces/workspace-trust) et l’[autorisation des tâches automatiques](https://code.visualstudio.com/docs/debugtest/tasks#_control-automatic-task-execution) se gèrent dans l’éditeur.
- **Reprendre dans Zed** vérifie le worktree et retrouve l’identifiant exact avec `session/list`, puis ouvre ce worktree. Dans Zed, utiliser **Thread History → Import Threads**, choisir l’agent et la session indiquée. La sélection du fil reste manuelle ; aucun lien `zed://agent` ne cible une session existante. Voir la [documentation des agents externes Zed](https://zed.dev/docs/ai/external-agents).
- **Zed + terminal de reprise**, pour les profils `claude-agent-acp` et `claude`, ouvre le worktree dans Zed et lance la CLI avec `--resume <id>` dans un **terminal séparé**, sans import ni recherche manuelle. L’adaptateur installé est utilisé avec `--cli`, sinon la commande native `claude` prend le relais. Windows ouvre une console PowerShell ; macOS utilise Terminal ; Linux cherche `x-terminal-emulator`, GNOME Terminal, Konsole, Xfce Terminal ou xterm. Les applications nécessaires sont vérifiées avant d’ouvrir Zed. Si le lancement du terminal échoue ensuite, un message indique que Zed est déjà ouvert. Le terminal reste indépendant de Dark Factory. Le terminal intégré à Zed n’est pas pilotable depuis sa [CLI](https://zed.dev/docs/reference/cli).
- **Copier la commande Claude Code** prépare `claude-agent-acp --cli --resume <id>` lorsque cet adaptateur est installé, sinon `claude --resume <id>`. Le changement de dossier et les arguments sont échappés pour PowerShell sous Windows ou le shell sous Linux/macOS. Ni les secrets ni les arguments privés du profil ne sont copiés ; les secrets de profil nécessaires au modèle doivent être disponibles séparément dans le terminal choisi.
- **Copier l’identifiant ACP** reste possible pour le diagnostic. Les agents incompatibles, historiques introuvables, profils modifiés, worktrees supprimés et sessions encore actives sont signalés. Les environnements Podman et démo ne sont pas repris sur le poste. Une ancienne exécution n’est proposée que si son empreinte permet d’établir le profil compatible.

## Conditions de reprise

La reprise en terminal utilise un environnement système filtré, sans recopier les secrets ni les arguments privés du profil. La CLI utilise son authentification et sa configuration natives ; les éventuels secrets nécessaires au modèle doivent être configurés pour elle. Aucun prompt n’est envoyé automatiquement. L’ouverture du worktree et du terminal est sérialisée avec les reprises internes et le nettoyage du worktree ; une fois ouverte, la conversation externe reste sous la responsabilité de l’opérateur.

Les profils démarrant l’adaptateur avec `node <chemin>/@agentclientprotocol/claude-agent-acp/dist/index.js` sont également reconnus : la reprise conserve Node et le chemin du script, sans les autres arguments du profil. Les anciennes sessions ayant un identifiant ACP et un worktree local encore disponible sont proposées sans migration. La section **Reprendre la session ACP** se trouve sous le contenu des onglets du panneau de détails du ticket, dans **Mes tickets** ou **Exécutions**.

Le client de recherche initialise seulement l’agent et parcourt son historique, sans `session/new`, `session/load` ni prompt. Pour une ancienne empreinte devenue différente, le profil actuel de la source sert uniquement de candidat : l’identifiant exact et son dossier doivent être confirmés dans `session/list` avant toute reprise. Les sessions natives déjà créées restent sous la responsabilité de l’agent.

---

[Relire, corriger et publier](REVUE.md) · [Sommaire](README.md) · [Dépannage](DEPANNAGE.md)
