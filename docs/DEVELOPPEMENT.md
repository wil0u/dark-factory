# Tests et distribution Windows

[Accueil](../README.md) · [Documentation](README.md) · Développer et intégrer

Depuis la racine du [dépôt cloné](DEMARRAGE.md), préparez le frontend avec `npm.cmd --prefix frontend ci`. Sous Linux ou macOS, utilisez `npm`. Relancez le build après chaque modification de `frontend/` pour régénérer `src/dark_factory/static/`.

## Contrôles et paquet Windows

```powershell
uv sync --frozen --extra desktop --extra build
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run pytest -q
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
./scripts/build-desktop.ps1
```

Le build produit `dist/DarkFactory/DarkFactory.exe` et `DarkFactoryCLI.exe`. Le second fournit une console pour le backend autonome et les sous-processus de démonstration et de supervision locale. Distribuer **le dossier complet**, pas seulement un `.exe`. WebView2 et Git restent des prérequis du poste. Les exécutables d’agents locaux et leurs dépendances doivent être installés séparément ; les runtimes Linux et images sont nécessaires uniquement au mode Podman. Le paquet applicatif embarque son propre Python.

Test du paquet construit :

```powershell
$env:DF_FROZEN_EXE = (Resolve-Path dist/DarkFactory/DarkFactoryCLI.exe).Path
uv run pytest -q tests/test_frozen.py
```

Le test Podman réel est opt-in : `DF_RUN_SANDBOX=1 uv run pytest -m sandbox`. Les tests des adaptateurs utilisent des réponses HTTP simulées ; ils ne prouvent pas la compatibilité avec votre organisation réelle. Les tests nécessitant un environnement non configuré sont marqués **skipped**.

Pour un smoke test en lecture seule sur un vrai board, définir `DF_LIVE_WORKFLOW` avec le chemin du workflow configuré et exécuter `uv run pytest -m integration`.

Consultez la [CI](../.github/workflows/ci.yml) et les [limites des tests](CONFORMANCE.md#ce-que-les-tests-prouvent).

---

[API locale](API.md) · [Sommaire](README.md) · [Adaptation de la spécification et validation](CONFORMANCE.md)
