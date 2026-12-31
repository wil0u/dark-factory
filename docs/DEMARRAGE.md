# Du clonage au premier ticket

[Accueil](../README.md) · [Documentation](README.md) · Utiliser Dark Factory

Ce parcours utilise GitHub et Claude en mode local. Pour une autre combinaison, choisissez votre [source](SOURCES.md) et votre [agent ACP](AGENTS-ACP.md).

## 1. Construire et essayer

Installez Git, [uv](https://docs.astral.sh/uv/) et Node.js 22.12 ou plus récent. Sous PowerShell, utilisez `npm.cmd` pour les commandes npm.

```bash
git clone https://github.com/wil0u/dark-factory.git
cd dark-factory
uv sync --frozen --extra desktop
npm --prefix frontend ci
npm --prefix frontend run build
uv run dark-factory serve --demo --open
```

Acceptez un ticket fictif. Quand son résultat apparaît, ouvrez **Diff** et vérifiez que le patch est disponible. La démo teste le dialogue ACP avec un agent déterministe. Elle ne vérifie ni vos accès distants ni Podman. Arrêtez le serveur avec Ctrl+C avant de continuer.

Pour tester la fenêtre de bureau, utilisez `uv run dark-factory desktop --demo`.

Le lien affiché par le serveur contient un jeton de connexion local dans son fragment. Le front le retire immédiatement et utilise ensuite un cookie HttpOnly/SameSite Strict. Ne publiez pas ce lien. Le backend écoute uniquement sur `127.0.0.1`.

## 2. Connecter Claude

Dark Factory communique avec l’agent via le protocole ACP. Installez l’adaptateur de Claude Code.

```bash
npm install -g @agentclientprotocol/claude-agent-acp
uv run dark-factory serve --open
```

Vous pouvez aussi lancer `uv run dark-factory desktop`. Le répertoire de données réel est distinct de celui de la démo.

Authentification, au choix :
- **Connexion Claude Code existante** : en mode local, l’agent reçoit votre répertoire utilisateur ; si `claude` est déjà connecté sur le poste, aucun secret n’est à déclarer (`secret_env` vide).
- **Clé API** : enregistrer la clé dans Configuration sous le nom `anthropic`, puis ajouter `"secret_env": {"ANTHROPIC_API_KEY": "keyring:anthropic"}` au profil. Une référence déclarée mais non renseignée bloque le lancement.

## 3. Relier une source à un clone

1. Préparez un clone Git du projet à modifier. Vérifiez que vous pouvez récupérer sa branche cible avec Git.
2. [Créez un jeton GitHub](https://github.com/settings/personal-access-tokens/new) limité à ce dépôt. Pour lire les issues, choisissez **Issues → Read-only**. Ajoutez les [droits de publication](REVUE.md#publier-une-pull-request) seulement si nécessaire.
3. Dans **Configuration → Ajouter une source**, choisissez GitHub. Indiquez `propriétaire/dépôt`, le dossier du clone, la [branche de base](SOURCES.md#branche-de-base) et le profil Claude.
4. Choisissez `dark-factory` comme label lançable. Laissez le démarrage automatique désactivé. Saisissez le jeton et son nom dans le formulaire.
5. Cliquez sur **Vérifier la connexion** et contrôlez le compte reconnu. **Ajouter la source** enregistre le jeton dans le coffre et crée la [configuration de la source](CONFIGURATION.md#configuration-de-la-source).
6. Lancez le diagnostic. Vérifiez Git, la source et la connexion de Claude. En cas d’erreur, suivez le [guide de dépannage](DEPANNAGE.md).

## 4. Relire le premier résultat

Dans GitHub, assignez-vous une issue ouverte et ajoutez le label `dark-factory`. Pour un premier essai, choisissez une modification facile à vérifier, comme corriger un exemple de commande.

Dans **Mes tickets**, cliquez sur **Actualiser**. Vérifiez la consigne et le dépôt, puis cliquez sur **Accepter**. Les commandes locales s’exécutent avec vos droits et les permissions ACP ponctuelles sont accordées automatiquement.

Ouvrez **Résultat** puis **Diff**. Contrôlez les fichiers et les tests avant de [valider ou publier](REVUE.md). La validation locale laisse l’issue ouverte.

---

[Sommaire](README.md) · [Tickets et plans](TICKETS.md)
