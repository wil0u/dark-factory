# Excel et SharePoint

[Accueil](../README.md) · [Documentation](README.md) · Configurer un projet

**[Classeur local](#excel-local)** pour lire une copie synchronisée sans application Entra. **[Microsoft Graph](#microsoft-graph)** pour travailler directement avec un tableau Excel ou une liste SharePoint et y écrire.

## Microsoft Graph

`kind: m365_excel` (les lignes d’un tableau Excel) ou `kind: m365_list` (les éléments d’une liste SharePoint), lus via Microsoft Graph (`src/dark_factory/microsoft.py`).

**Connexion avec le compte de l’utilisateur.** Dark Factory agit avec les droits de la personne connectée (permissions déléguées), par le flux *device code* : un code à saisir sur `https://microsoft.com/devicelogin`. Prérequis, une fois par organisation : une application Entra ID (Inscriptions d’applications) avec **Autoriser les flux de clients publics** activé et les permissions déléguées `User.Read`, `Sites.ReadWrite.All` et `offline_access`. Selon la politique du tenant, un administrateur doit donner son consentement.

- Interface : Configuration › Sources › Ajouter, type « Excel (Microsoft 365) » ou « Liste SharePoint », puis **Se connecter à Microsoft 365**. Le serveur garde le *device code* ; la page ne reçoit que le code à saisir.
- CLI : `dark-factory m365-login --client-id <GUID> --tenant contoso.com --secret m365-backlog`.

Le coffre ne contient que le *refresh token*, sous le nom du secret de la source. L’adaptateur l’échange contre des jetons d’accès d’une heure et enregistre le nouveau *refresh token* que Microsoft renvoie. Une connexion révoquée ou expirée (`invalid_grant`) donne `tracker_auth_error` : il faut se reconnecter depuis le formulaire ou avec la commande.

Clés de `provider` communes : `client_id` (requis), `tenant` (ID ou domaine ; défaut `organizations`), `token_ref`, `active_labels` (tags rendant un ticket lançable ; vide = tous), et les colonnes, désignées par leur nom affiché :

| Clé | Défaut | Rôle |
|---|---|---|
| `title_column` | `Title` | Titre du ticket, requis |
| `state_column` | `Status` | État ; comparé à `active_states` et `terminal_states`, sans casse |
| `description_column` | `Description` | Optionnelle. Le texte enrichi (HTML) est réduit à son texte |
| `labels_column` | — | Optionnelle. Valeurs séparées par `,` ou `;`, ou colonne à choix multiple |
| `assignee_column` | — | Optionnelle. Vide : tous les tickets sont ceux de l’utilisateur |

Une colonne requise ou nommée explicitement mais absente donne `tracker_config_error`. Les états sont libres : `active_states` et `terminal_states` sont obligatoires, comme pour Azure DevOps.

**Excel** (`m365_excel`). `file` : le lien du fichier (Partager › Copier le lien, résolu par `/shares`), ou son chemin dans la bibliothèque du site `site`, ou dans le OneDrive de l’utilisateur sans `site`. `table` : le nom du tableau Excel (une plage simple ne suffit pas). `id_column` (défaut `ID`) : un identifiant unique par ligne, rempli par l’équipe, car Excel ne donne pas d’identité stable à une ligne. Une ligne sans ID est ignorée ; un ID présent sur plusieurs lignes est ignoré sur toutes. Le tableau est lu en une requête (`/range`). Une écriture retrouve d’abord la ligne par son ID, puis ne réécrit que les cellules modifiées. `id=xl:<hash-instance>:<ID>`. La colonne responsable contient un e-mail ou un nom, comparé à ceux du compte. Création : nouvelle ligne avec l’ID numérique suivant, le premier état actif, l’e-mail de l’utilisateur.

**Liste SharePoint** (`m365_list`). `list` : l’adresse de la liste (le site en est déduit), ou son nom (affiché ou d’URL) avec `site`. Les noms affichés des colonnes sont traduits en noms internes (`/columns`). `Title` désigne toujours la colonne titre, quelle que soit la langue du site. `id=spl:<hash-instance>:<ID élément>`. Les états sont filtrés par Dark Factory : un filtre côté SharePoint exigerait une colonne indexée. Une colonne **Personne** est comparée à l’identifiant de l’utilisateur dans la liste des utilisateurs du site ; sinon, la colonne texte est comparée à son e-mail ou à son nom. « M’attribuer », la création et le retrait des tags de démarrage écrivent dans les champs de l’élément.

Limites : pas de commentaires (la publication d’un plan sur le ticket n’est pas proposée), pas de diagnostic d’écriture, pas de priorité. Graph applique ses limites de débit (`429` et `Retry-After`).

- [Flux device code](https://learn.microsoft.com/entra/identity-platform/v2-oauth2-device-code)
- [Tableaux Excel dans Graph](https://learn.microsoft.com/graph/api/resources/table)
- [Éléments de liste](https://learn.microsoft.com/graph/api/resources/listitem)
- [Accès par lien de partage](https://learn.microsoft.com/graph/api/shares-get)

## Excel local

`kind: excel_file`. Cette source lit un classeur présent sur le poste, en général un fichier SharePoint synchronisé par OneDrive (« Synchroniser » ou « Ajouter un raccourci à Mon OneDrive »). Elle ne demande **ni application Entra ID ni secret** : OneDrive tient la copie locale à jour, dans les deux sens, et Dark Factory la relit à chaque lecture des tickets. Seuls les changements du fichier provoquent une nouvelle analyse, détectés par sa date de modification et sa taille.

Le suivi des tickets est en lecture seule. Modifiez le responsable, les lignes et les tags dans Excel. Pendant la configuration, **Ajouter au fichier** permet exceptionnellement d’ajouter des colonnes après confirmation. Lisez les [précautions](#aperçu-et-aide-à-la-configuration) avant de le faire.

Clés de `provider` :

- `path` (requis) : chemin absolu du `.xlsx` ou `.xlsm`. Sous Windows, clic droit › « Copier en tant que chemin d’accès » ; les guillemets ajoutés sont retirés par le formulaire.
- `table` : nom d’un tableau Excel, sinon d’une feuille. Vide : le seul tableau du classeur s’il n’y en a qu’un, sinon la première feuille, avec l’en-tête en première ligne.
- `header_row` : numéro, dans Excel, de la ligne qui contient les noms de colonnes, quand la feuille commence par un titre ou des notes. Vide : la ligne 1. Ignoré pour un tableau Excel, qui a son propre en-tête. Dans le formulaire, « Ligne des en-têtes » la propose parmi les 20 premières.
- `id_column` (défaut `ID`) et les colonnes `title_column`, `state_column`, `description_column`, `labels_column`, `assignee_column`, comme pour Excel Microsoft 365.
- `me` : avec une colonne responsable, votre nom ou e-mail tel qu’il est écrit dans le fichier (plusieurs, séparés par des virgules). Requis dans ce cas.

Les valeurs lues sont celles qu’Excel a calculées et enregistrées, pas les formules. `id=xlf:<hash-instance>:<ID>`. Un fichier absent (OneDrive arrêté ou déconnecté) ou illisible pendant sa mise à jour donne une erreur réessayable : `source_file_missing` ou `source_file_unreadable`. Le nom du board affiche la date de dernière modification du fichier, pour repérer une copie qui ne se met plus à jour. Conseil : clic droit › « Toujours conserver sur cet appareil », pour que OneDrive garde le fichier sur le disque.

### Aperçu et aide à la configuration

Dès qu’un chemin valide est saisi, le formulaire ouvre le fichier en lecture (`POST /api/v1/sources/excel/preview`) et affiche :

- les tableaux et les feuilles du classeur, pour choisir la zone ;
- l’en-tête et les 8 premières lignes, avec pour chaque colonne un menu de rôle (ID, Titre, Statut, Description, Tags, Responsable) ;
- les valeurs de la colonne statut sous forme de pastilles. Chaque clic fait passer une valeur d’ignorée à active, puis à terminale.

Des règles proposent les rôles à partir des noms de colonnes (`N°`, `Intitulé`, `État`…) puis, à défaut, à partir des valeurs : entiers uniques pour l’ID, peu de valeurs dont une terminée pour le statut. Les valeurs ressemblant à « terminé », « fait », « clos » ou « abandonné » sont proposées comme états terminaux. Une recommandation signale ce qui manque ou pose problème : pas d’ID, IDs vides ou en double, pas de titre, pas de statut, et en option une colonne de tags. Sous les boutons, le formulaire liste aussi les informations encore manquantes, pour tous les types de source.

**Demander à l’agent** (`POST /api/v1/sources/excel/agent`) : l’agent choisi pour la source reçoit l’en-tête et 10 lignes, sans aucun outil (chaque demande de permission est refusée), et répond en JSON. Il propose un rôle par colonne, les états actifs et terminaux, les colonnes à créer et des conseils. Seuls les noms de colonnes réellement présents dans l’en-tête sont retenus. « Appliquer les suggestions » les reporte dans le formulaire. Cette demande n’est disponible qu’en mode local (ou démo), et l’échantillon part chez le fournisseur du modèle.

**Ajouter au fichier** (`POST /api/v1/sources/excel/columns`) : seule écriture faite par Dark Factory, toujours après confirmation. Elle ajoute une colonne `ID` (numérotée à partir de 1), `Statut` (à « À faire ») ou `Tags` (vide), à droite des données, pour les lignes non vides, et étend le tableau Excel s’il y en a un. L’écriture est refusée :

- si le fichier est ouvert dans Excel sur ce poste (fichier verrou `~$…`) ;
- si la colonne existe déjà, ou si la colonne à droite des données n’est pas vide ;
- si le fichier a changé depuis sa lecture.

Une copie est gardée avant l’écriture, dans `<data-dir>/excel-backups/`, hors du dossier synchronisé. OneDrive envoie ensuite la modification à SharePoint. Attention : la bibliothèque utilisée (`openpyxl`) peut ne pas conserver les graphiques et les images du classeur.

### Donner aux agents l’accès à Excel, SharePoint et OneDrive

C’est distinct de la source de tickets : il s’agit de laisser l’agent lire un document pendant son travail. On déclare pour cela un serveur MCP Microsoft 365 dans le profil (voir les [serveurs MCP](MCP.md)). Par exemple [`@softeria/ms-365-mcp-server`](https://github.com/softeria/ms-365-mcp-server), en stdio, avec `--org-mode` pour SharePoint :

```json
{"name": "ms365", "command": "npx", "args": ["-y", "@softeria/ms-365-mcp-server", "--org-mode"]}
```

Ce serveur gère sa propre connexion et ne réutilise pas le jeton de la source. Il faut se connecter une fois sur le poste avec `npx @softeria/ms-365-mcp-server --login` : son jeton est mis en cache dans le coffre du système. Il fonctionne donc en mode local. En Podman, il faut l’installer dans l’image et lui fournir un jeton. Les sessions de planification refusent les outils d’écriture.

---

[Connecter une source](SOURCES.md) · [Sommaire](README.md) · [Agents ACP et isolation](AGENTS-ACP.md)
