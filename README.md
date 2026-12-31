# Dark Factory

Dark Factory transforme un ticket en proposition de code à relire. Vous choisissez la tâche, un agent de programmation travaille sur une branche dédiée et vous décidez quoi publier. L’application fonctionne sur votre poste, dans une fenêtre ou un navigateur.

**[Premier ticket](docs/DEMARRAGE.md) · [Tous les guides](docs/README.md) · [Configuration](docs/CONFIGURATION.md) · [Architecture](docs/ARCHITECTURE.md)**

```mermaid
flowchart LR
  T["Ticket assigné"] --> A{"Votre choix"}
  A -->|Workflow YAML| P["Étapes et validations humaines"]
  A -->|Agent direct| E["Agent ACP"]
  P --> D
  E --> D["Diff et tests"]
  D -->|Corriger| E
  D --> V["Validation locale"]
  D --> G["PR GitHub en local"]
  classDef human fill:#dbeafe,stroke:#2563eb,color:#172554
  classDef result fill:#dcfce7,stroke:#15803d,color:#14532d
  class A,P,D human
  class V,G result
```

## Essayer sans compte

Depuis le dépôt cloné, avec Git, [uv](https://docs.astral.sh/uv/) pour Python 3.12 et Node.js 22.12 ou plus récent, lancez la démo dans votre navigateur. Sous PowerShell, utilisez `npm.cmd` à la place de `npm`.

```bash
uv sync --frozen --extra desktop
npm --prefix frontend ci
npm --prefix frontend run build
uv run dark-factory serve --demo --open
```

Dans **Mes tickets**, acceptez un des trois tickets fictifs puis ouvrez **Diff**. L’agent de démonstration produit un vrai patch dans son propre dépôt Git, sans contacter de modèle ni de service de tickets.

Avec le paquet Windows, gardez le dossier complet et lancez `DarkFactory.exe`. Retrouvez aussi les [guides en ligne](https://github.com/wil0u/dark-factory/tree/main/docs).

## Passer à un projet réel

| Vous voulez… | Guide |
| --- | --- |
| Connecter GitHub, GitLab, Azure DevOps, Excel ou SharePoint | [Choisir une source](docs/SOURCES.md) |
| Confier une tâche à Claude, dcode, Antigravity ou Pi | [Configurer un agent](docs/AGENTS-ACP.md) |
| Configurer un workflow, corriger ou publier | [Tickets et plans](docs/TICKETS.md) · [Revue et PR](docs/REVUE.md) |
| Déclencher un profil par tag ou lui donner des outils | [Automatisation](docs/AUTOMATISATION.md) · [MCP](docs/MCP.md) |
| Contribuer | [Tests et distribution](docs/DEVELOPPEMENT.md) · [API locale](docs/API.md) |

> [!IMPORTANT]
> Par défaut, vous approuvez chaque lancement. En mode local, le worktree sépare les fichiers de la tâche mais les commandes de l’agent disposent de vos droits. Consultez les [modes d’exécution](docs/AGENTS-ACP.md#isolation) avant de lancer du code.

## Licence

Dark Factory est distribué sous la [licence Apache 2.0](LICENSE). Les contributions proposées par pull request sont acceptées sous cette même licence (section 5 de la licence).
