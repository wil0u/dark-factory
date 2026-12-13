import { DiagnosticCheck, SourceConnection, TicketItem } from '../types/factory';

export const INITIAL_CONFIG_JSON = `{
  "executionMode": "local",
  "agentProfile": { "provider": "claude-code", "command": "claude --acp" },
  "sources": [
    { "name": "qa-campaign", "type": "azure-devops", "org": "acme-qa", "secret": "keyring:azdo-qa" },
    { "name": "gitlab-core", "type": "gitlab", "url": "https://gitlab.acme.internal", "secret": "keyring:gitlab-personal" },
    { "name": "azdo-team", "type": "azure-devops", "org": "acme-core", "secret": "keyring:azdo-team" }
  ],
  "worktreesDir": ".worktrees",
  "requireHumanApproval": true
}`;

export const INITIAL_SOURCES: SourceConnection[] = [
  {
    name: 'qa-campaign',
    type: 'azure-devops',
    connected: true,
    identity: 'm.dupont@acme.fr',
    boards: ['QA-Backlog', 'Campagnes-2026'],
    secretRef: 'keyring:azdo-qa',
  },
  {
    name: 'gitlab-core',
    type: 'gitlab',
    connected: true,
    identity: '@mdupont',
    boards: ['core/api', 'core/exports'],
    secretRef: 'keyring:gitlab-personal',
  },
  {
    name: 'azdo-team',
    type: 'azure-devops',
    connected: false,
    errorMessage: "Échec d'authentification : jeton expiré",
    secretRef: 'keyring:azdo-team',
  },
];

export const INITIAL_DIAGNOSTICS: DiagnosticCheck[] = [
  { id: 'git', label: 'Git installé', ok: true, detail: 'git version 2.47.1' },
  { id: 'acp', label: 'Commande ACP trouvée', ok: true, detail: '/usr/local/bin/claude' },
  { id: 'keyring', label: 'Coffre système disponible', ok: true, detail: 'libsecret-1' },
  {
    id: 'podman',
    label: 'Podman absent',
    ok: false,
    detail: 'Requis uniquement pour le mode Isolé — Podman',
  },
];

export const INITIAL_TICKETS: TicketItem[] = [
  {
    id: 'ADO-648',
    title: 'Export CSV des contrôles',
    status: 'À examiner',
    eligible: true,
    source: 'qa-campaign',
    boardStatus: 'New',
    priority: 2,
    desc:
      "Ajouter un endpoint et un bouton d'export CSV sur l'écran de synthèse des contrôles qualité.\n" +
      "Le fichier généré doit inclure l'identifiant du lot, la date de vérification au format ISO-8601, le statut du contrôle et le motif éventuel de rejet.\n\n" +
      'Contraintes : encodage UTF-8 avec BOM, séparateur point-virgule, couverture par tests unitaires.',
    labels: ['export', 'qualité', 'backend'],
    branch: 'dark-factory/ado-648-export-csv',
    worktree: '.worktrees/ado-648',
    executionMode: 'Local',
    hasRun: false,
    durationSec: 0,
    externalTicketUrl: 'https://dev.azure.com/acme-qa/Campagnes-2026/_workitems/edit/648',
    externalBoardUrl: 'https://dev.azure.com/acme-qa/Campagnes-2026/_boards/board/t/QA-Backlog',
    report: {
      summary:
        "L'implémentation de l'export CSV des contrôles est terminée sur une branche isolée, sans modification du schéma de base de données.",
      changesTitle: 'Modifications apportées',
      changes: [
        'Ajout du formateur formatControlRow avec BOM UTF-8 et échappement RFC 4180.',
        'Exposition de la route GET /api/controls/export.csv.',
        'Ajout des tests unitaires couvrant les lots vides et les caractères spéciaux.',
      ],
      checks: [
        {
          id: 'chk-1',
          command: 'pytest -q',
          passed: true,
          summary: '14 réussis',
          output: '14 passed in 0.84s',
        },
        {
          id: 'chk-2',
          command: 'npm test',
          passed: false,
          summary: '1 échec',
          output:
            'FAIL src/exports/controlsCsv.spec.ts\n  Expected separator ";" in header row, received ","',
        },
      ],
    },
    diffFiles: [
      {
        path: 'src/exports/controlsCsv.ts',
        additions: 12,
        deletions: 3,
        hunkHeader: '@@ -12,4 +12,11 @@',
        lines: [
          { type: 'context', content: '  export function formatControlRow(row: ControlItem): string {' },
          { type: 'del', content: '-   return `${row.id},${row.status}`;' },
          { type: 'add', content: "+   const bom = '\\uFEFF';" },
          {
            type: 'add',
            content: '+   const safeReason = `"${(row.reason ?? \'\').replace(/"/g, \'""\')}"`;',
          },
          {
            type: 'add',
            content: '+   return `${bom}${row.id};${row.checkedAtIso};${row.status};${safeReason}`;',
          },
          { type: 'context', content: '  }' },
        ],
      },
      {
        path: 'tests/exports/controlsCsv.spec.ts',
        additions: 28,
        deletions: 0,
        hunkHeader: '@@ -1,0 +1,28 @@',
        lines: [
          { type: 'add', content: "+ import { formatControlRow } from '../../src/exports/controlsCsv';" },
          { type: 'add', content: "+ describe('formatControlRow', () => {" },
          { type: 'add', content: "+   it('inclut le BOM UTF-8 et le séparateur point-virgule', () => {" },
          {
            type: 'add',
            content:
              "+     const line = formatControlRow({ id: 'LOT-42', checkedAtIso: '2026-12-10T09:12:00Z', status: 'REJET', reason: 'Casse \"A\"' });",
          },
          {
            type: 'add',
            content:
              "+     expect(line).toBe('\\uFEFFLOT-42;2026-12-10T09:12:00Z;REJET;\"Casse \"\"A\"\"\"');",
          },
          { type: 'add', content: '+   });' },
          { type: 'add', content: '+ });' },
        ],
      },
    ],
    activity: [
      { id: 'a1', timestamp: '14:08:12', text: "Préparation de l'espace de travail" },
      { id: 'a2', timestamp: '14:08:15', text: 'Agent démarré' },
      {
        id: 'a3',
        timestamp: '14:08:41',
        text: 'Terminal',
        command: 'PYTHONPATH=src python -m unittest discover',
      },
      {
        id: 'a4',
        timestamp: '14:08:44',
        text: '✓ python -m unittest',
        tone: 'success',
      },
      { id: 'a5', timestamp: '14:09:02', text: 'Plan mis à jour' },
      { id: 'a6', timestamp: '14:09:19', text: '✕ pytest -q', tone: 'error' },
      { id: 'a7', timestamp: '14:09:24', text: 'Exécution terminée' },
    ],
  },
  {
    id: 'ADO-651',
    title: 'Normaliser les dates du brief',
    status: 'En cours',
    eligible: true,
    source: 'qa-campaign',
    boardStatus: 'Active',
    priority: 1,
    desc:
      'Uniformiser le parsing des dates saisies dans le brief campagne (formats JJ/MM/AAAA et ISO) avant enregistrement en base.',
    labels: ['brief', 'dates', 'parsing'],
    branch: 'dark-factory/ado-651-normaliser-dates',
    worktree: '.worktrees/ado-651',
    executionMode: 'Podman',
    hasRun: true,
    durationSec: 102,
    currentStepText: '↳ Terminal · pytest tests/brief_dates.spec.py',
    externalTicketUrl: 'https://dev.azure.com/acme-qa/Campagnes-2026/_workitems/edit/651',
    externalBoardUrl: 'https://dev.azure.com/acme-qa/Campagnes-2026/_boards/board/t/QA-Backlog',
    report: {
      summary:
        'Exécution en cours. Le compte rendu complet sera disponible une fois la tâche terminée.',
      changesTitle: 'Modifications en cours',
      changes: [
        'Analyse des formats JJ/MM/AAAA et YYYY-MM-DD dans src/brief/parseDate.ts.',
        'Validation des cas limites sur les années bissextiles.',
      ],
      checks: [
        {
          id: 'chk-651-1',
          command: 'python -m unittest',
          passed: true,
          summary: '9 réussis',
          output: 'Ran 9 tests in 0.41s — OK',
        },
      ],
    },
    diffFiles: [
      {
        path: 'src/brief/parseDate.ts',
        additions: 7,
        deletions: 3,
        hunkHeader: '@@ -8,3 +8,7 @@',
        lines: [
          { type: 'context', content: '  export function parseBriefDate(raw: string): string {' },
          { type: 'del', content: '-   return new Date(raw).toISOString();' },
          { type: 'add', content: '+   return normalizeFrenchOrIsoDate(raw);' },
          { type: 'context', content: '  }' },
        ],
      },
    ],
    activity: [
      { id: 'b1', timestamp: '14:23:10', text: "Préparation de l'espace de travail" },
      { id: 'b2', timestamp: '14:23:14', text: 'Agent démarré (conteneur Podman)' },
      { id: 'b3', timestamp: '14:23:38', text: 'Plan mis à jour' },
      {
        id: 'b4',
        timestamp: '14:24:12',
        text: 'Terminal',
        command: 'PYTHONPATH=src python -m unittest discover',
      },
      { id: 'b5', timestamp: '14:24:19', text: '✓ python -m unittest', tone: 'success' },
      {
        id: 'b6',
        timestamp: '14:24:48',
        text: 'Terminal',
        command: 'pytest tests/brief_dates.spec.py',
        tone: 'info',
      },
    ],
  },
  {
    id: 'GL-114',
    title: "Filtrage des lots archivés dans l'export",
    status: 'À revoir',
    eligible: true,
    source: 'gitlab-core',
    boardStatus: 'In Review',
    priority: 2,
    desc:
      "Exclure par défaut les lots au statut archivé lors de la génération de l'export mensuel, tout en conservant une option explicite pour les inclure.",
    labels: ['export', 'lots', 'gitlab'],
    branch: 'dark-factory/gl-114-lots-archives',
    worktree: '.worktrees/gl-114',
    executionMode: 'Local',
    hasRun: true,
    durationSec: 198,
    externalTicketUrl: 'https://gitlab.acme.internal/core/exports/-/issues/114',
    externalBoardUrl: 'https://gitlab.acme.internal/core/exports/-/boards',
    report: {
      summary:
        "Le filtrage des lots archivés est en place sur l'export mensuel avec le paramètre booléen includeArchived (false par défaut).",
      changesTitle: 'Modifications apportées',
      changes: [
        'Ajout du filtre status !== "ARCHIVED" dans buildMonthlyExportQuery.',
        'Support du paramètre query ?includeArchived=true côté contrôleur.',
        'Ajout de 6 cas de tests vérifiant la rétrocompatibilité API.',
      ],
      checks: [
        {
          id: 'chk-114-1',
          command: 'npm test -- exportLots',
          passed: true,
          summary: '18 réussis',
          output: '18 passed (18 total) in 1.12s',
        },
        {
          id: 'chk-114-2',
          command: 'npm run lint',
          passed: true,
          summary: '0 erreur',
          output: 'No lint errors found.',
        },
      ],
    },
    diffFiles: [
      {
        path: 'src/exports/monthlyExport.ts',
        additions: 9,
        deletions: 2,
        hunkHeader: '@@ -24,4 +24,11 @@',
        lines: [
          { type: 'context', content: '  export function buildMonthlyExportQuery(opts: ExportOpts) {' },
          { type: 'del', content: '-   return db.lots.findMany({ where: { campaignId: opts.id } });' },
          { type: 'add', content: '+   const includeArchived = opts.includeArchived === true;' },
          { type: 'add', content: '+   return db.lots.findMany({' },
          {
            type: 'add',
            content:
              "+     where: { campaignId: opts.id, ...(includeArchived ? {} : { status: { not: 'ARCHIVED' } }) },",
          },
          { type: 'add', content: '+   });' },
          { type: 'context', content: '  }' },
        ],
      },
      {
        path: 'tests/exports/monthlyExport.spec.ts',
        additions: 19,
        deletions: 0,
        hunkHeader: '@@ -1,0 +1,19 @@',
        lines: [
          { type: 'add', content: "+ it('exclut les lots archivés par défaut', async () => {" },
          {
            type: 'add',
            content: "+   const res = await buildMonthlyExportQuery({ id: 'C-2026' });",
          },
          { type: 'add', content: "+   expect(res.every((l) => l.status !== 'ARCHIVED')).toBe(true);" },
          { type: 'add', content: '+ });' },
        ],
      },
    ],
    activity: [
      { id: 'c1', timestamp: '11:12:04', text: "Préparation du worktree .worktrees/gl-114" },
      { id: 'c2', timestamp: '11:12:09', text: 'Agent démarré (mode local)' },
      { id: 'c3', timestamp: '11:13:02', text: 'Modification de src/exports/monthlyExport.ts' },
      { id: 'c4', timestamp: '11:14:21', text: 'Terminal', command: 'npm test -- exportLots' },
      { id: 'c5', timestamp: '11:14:25', text: '✓ 18 tests réussis', tone: 'success' },
      { id: 'c6', timestamp: '11:15:22', text: 'Prêt pour relecture humaine' },
    ],
  },
  {
    id: 'GL-118',
    title: 'Correction fuseau horaire rapport hebdo',
    status: 'À revoir',
    eligible: true,
    source: 'gitlab-core',
    boardStatus: 'In Review',
    priority: 2,
    desc:
      "Convertir les bornes de semaine en Europe/Paris avant l'agrégation SQL du rapport hebdomadaire.",
    labels: ['rapport', 'timezone', 'sql'],
    branch: 'dark-factory/gl-118-fuseau-horaire',
    worktree: '.worktrees/gl-118',
    executionMode: 'Podman',
    hasRun: true,
    durationSec: 125,
    externalTicketUrl: 'https://gitlab.acme.internal/core/api/-/issues/118',
    externalBoardUrl: 'https://gitlab.acme.internal/core/api/-/boards',
    report: {
      summary:
        'Les bornes hebdomadaires sont désormais calculées en Europe/Paris (CET/CEST) puis converties en UTC pour la clause BETWEEN SQL.',
      changesTitle: 'Modifications apportées',
      changes: [
        'Utilisation de Intl.DateTimeFormat avec timeZone: "Europe/Paris" dans getWeekBounds.',
        'Mise à jour de la requête hebdomadaire pour éviter le décalage du dimanche soir.',
      ],
      checks: [
        {
          id: 'chk-118-1',
          command: 'pytest tests/reports/test_weekly_tz.py',
          passed: true,
          summary: '11 réussis',
          output: '11 passed in 0.62s (CET + CEST transition covered)',
        },
      ],
    },
    diffFiles: [
      {
        path: 'src/reports/weeklyBounds.py',
        additions: 10,
        deletions: 4,
        hunkHeader: '@@ -14,5 +14,11 @@',
        lines: [
          { type: 'context', content: '  def get_week_bounds(anchor_date: date) -> tuple[datetime, datetime]:' },
          { type: 'del', content: '-     start = datetime.combine(anchor_date, time.min, tzinfo=timezone.utc)' },
          { type: 'add', content: '+     paris = ZoneInfo("Europe/Paris")' },
          { type: 'add', content: '+     local_start = datetime.combine(anchor_date, time.min, tzinfo=paris)' },
          { type: 'add', content: '+     start = local_start.astimezone(timezone.utc)' },
          { type: 'context', content: '      return start, start + timedelta(days=7)' },
        ],
      },
    ],
    activity: [
      { id: 'd1', timestamp: '13:04:10', text: "Préparation de l'espace de travail" },
      { id: 'd2', timestamp: '13:04:16', text: 'Agent démarré (conteneur Podman)' },
      { id: 'd3', timestamp: '13:05:38', text: 'Terminal', command: 'pytest tests/reports/test_weekly_tz.py' },
      { id: 'd4', timestamp: '13:05:41', text: '✓ 11 tests réussis', tone: 'success' },
      { id: 'd5', timestamp: '13:06:15', text: 'Prêt pour relecture humaine' },
    ],
  },
  {
    id: 'ADO-642',
    title: 'RDG calcul date de Début de campagne',
    status: 'Validé localement',
    eligible: true,
    source: 'qa-campaign',
    boardStatus: 'Active',
    priority: 1,
    desc:
      'Appliquer la règle de gestion sur le calcul automatique de la date de début de campagne lorsque le brief est validé après 17h.',
    labels: ['rdg', 'campagne', 'métier'],
    branch: 'dark-factory/ado-642-rdg-date-debut',
    worktree: '.worktrees/ado-642',
    executionMode: 'Local',
    hasRun: true,
    durationSec: 251,
    externalTicketUrl: 'https://dev.azure.com/acme-qa/Campagnes-2026/_workitems/edit/642',
    externalBoardUrl: 'https://dev.azure.com/acme-qa/Campagnes-2026/_boards/board/t/QA-Backlog',
    report: {
      summary:
        'La règle de gestion de bascule à J+1 ouvré après 17h00 heure de Paris est implémentée et validée localement.',
      changesTitle: 'Modifications apportées',
      changes: [
        'Décalage automatique au prochain jour ouvré si validation >= 17:00 Europe/Paris.',
        'Prise en compte des jours fériés configurés dans le calendrier campagne.',
      ],
      checks: [
        {
          id: 'chk-642-1',
          command: 'npm test -- campaignStartDate',
          passed: true,
          summary: '22 réussis',
          output: '22 passed in 0.91s',
        },
      ],
    },
    diffFiles: [
      {
        path: 'src/campaigns/computeStartDate.ts',
        additions: 14,
        deletions: 2,
        hunkHeader: '@@ -18,4 +18,16 @@',
        lines: [
          { type: 'context', content: '  export function computeCampaignStartDate(validatedAt: Date): Date {' },
          { type: 'del', content: '-   return addBusinessDays(validatedAt, 1);' },
          { type: 'add', content: '+   const hourParis = getParisHour(validatedAt);' },
          { type: 'add', content: '+   const offsetDays = hourParis >= 17 ? 2 : 1;' },
          { type: 'add', content: '+   return addBusinessDays(validatedAt, offsetDays);' },
          { type: 'context', content: '  }' },
        ],
      },
    ],
    activity: [
      { id: 'e1', timestamp: '09:40:02', text: "Préparation de l'espace de travail" },
      { id: 'e2', timestamp: '09:40:08', text: 'Agent démarré (mode local)' },
      { id: 'e3', timestamp: '09:43:50', text: '✓ 22 tests réussis', tone: 'success' },
      { id: 'e4', timestamp: '09:44:13', text: 'Validé localement par l’utilisateur', tone: 'success' },
    ],
  },
  {
    id: 'ADO-639',
    title: 'Calcul et comparaison libellé campagne',
    status: 'Échec',
    eligible: true,
    source: 'azdo-team',
    boardStatus: 'Active',
    priority: 1,
    desc:
      "Comparer les libellés normalisés sans tenir compte des accents ni des espaces multiples lors de l'import Azure DevOps.",
    labels: ['import', 'normalisation', 'azdo'],
    branch: 'dark-factory/ado-639-libelle-campagne',
    worktree: '.worktrees/ado-639',
    executionMode: 'Podman',
    hasRun: true,
    durationSec: 114,
    errorMsg:
      'Échec de la suite de tests (code de sortie 1) : AssertionError dans tests/test_campaign_label.py::test_normalize_accents.',
    externalTicketUrl: 'https://dev.azure.com/acme-core/Team/_workitems/edit/639',
    externalBoardUrl: 'https://dev.azure.com/acme-core/Team/_boards',
    report: {
      summary:
        "L'exécution s'est arrêtée lors de la vérification des cas accentués composés (NFD vs NFC).",
      changesTitle: 'Modifications partielles',
      changes: [
        'Ajout de normalize_label dans src/import/label_matcher.py.',
        'Échec sur test_normalize_accents avec ligatures œ/æ.',
      ],
      checks: [
        {
          id: 'chk-639-1',
          command: 'pytest tests/test_campaign_label.py',
          passed: false,
          summary: '1 échec',
          output:
            "AssertionError: assert 'campagne ete' == 'campagne été'\n  E   'campagne ete' != 'campagne été' (ligature handling missing)",
        },
      ],
    },
    diffFiles: [
      {
        path: 'src/import/label_matcher.py',
        additions: 6,
        deletions: 1,
        hunkHeader: '@@ -5,2 +5,7 @@',
        lines: [
          { type: 'context', content: '  def normalize_label(raw: str) -> str:' },
          { type: 'del', content: '-     return raw.strip().lower()' },
          { type: 'add', content: '+     cleaned = " ".join(raw.split()).lower()' },
          { type: 'add', content: '+     return unicodedata.normalize("NFKD", cleaned)' },
        ],
      },
    ],
    activity: [
      { id: 'f1', timestamp: '10:15:00', text: "Préparation de l'espace de travail" },
      { id: 'f2', timestamp: '10:15:05', text: 'Agent démarré (conteneur Podman)' },
      { id: 'f3', timestamp: '10:16:40', text: 'Terminal', command: 'pytest tests/test_campaign_label.py' },
      { id: 'f4', timestamp: '10:16:54', text: '✕ pytest tests/test_campaign_label.py (exit 1)', tone: 'error' },
    ],
  },
  {
    id: 'ADO-653',
    title: 'Validation format IBAN fournisseur',
    status: 'À examiner',
    eligible: true,
    source: 'qa-campaign',
    boardStatus: 'New',
    priority: 3,
    desc:
      'Vérifier la clé modulo 97 des IBAN saisis dans le formulaire fournisseur et afficher un message explicite en français.',
    labels: ['fournisseur', 'validation'],
    branch: 'dark-factory/ado-653-validation-iban',
    worktree: '.worktrees/ado-653',
    executionMode: 'Local',
    hasRun: false,
    durationSec: 0,
    externalTicketUrl: 'https://dev.azure.com/acme-qa/Campagnes-2026/_workitems/edit/653',
    externalBoardUrl: 'https://dev.azure.com/acme-qa/Campagnes-2026/_boards/board/t/QA-Backlog',
    report: {
      summary:
        'Validation IBAN modulo 97 prête à être implémentée sur le formulaire fournisseur.',
      changesTitle: 'Plan proposé',
      changes: [
        'Créer validateIbanMod97 avec nettoyage des espaces et conversion alphanumérique.',
        'Retourner le message « Clé IBAN invalide » en cas de reste différent de 1.',
      ],
      checks: [],
    },
    diffFiles: [
      {
        path: 'src/suppliers/validateIban.ts',
        additions: 18,
        deletions: 0,
        hunkHeader: '@@ -1,0 +1,18 @@',
        lines: [
          { type: 'add', content: '+ export function validateIbanMod97(iban: string): boolean {' },
          { type: 'add', content: "+   const clean = iban.replace(/\\s+/g, '').toUpperCase();" },
          { type: 'add', content: '+   if (!/^[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}$/.test(clean)) return false;' },
          { type: 'add', content: '+   return mod97(clean.slice(4) + clean.slice(0, 4)) === 1;' },
          { type: 'add', content: '+ }' },
        ],
      },
    ],
    activity: [
      { id: 'g1', timestamp: '14:30:00', text: 'Ticket synchronisé depuis qa-campaign' },
    ],
  },
  {
    id: 'ADO-655',
    title: 'Nettoyage cache Redis après import',
    status: 'À examiner',
    eligible: false,
    ineligibleReason: 'Ce ticket ne remplit pas les conditions de lancement du workflow',
    source: 'azdo-team',
    boardStatus: 'New',
    priority: 2,
    desc:
      "Invalider les clés de cache de la campagne concernée dès la fin du job d'import asynchrone.",
    labels: ['redis', 'infra', 'bloqué'],
    branch: 'dark-factory/ado-655-cache-redis',
    worktree: '.worktrees/ado-655',
    executionMode: 'Local',
    hasRun: false,
    durationSec: 0,
    externalTicketUrl: 'https://dev.azure.com/acme-core/Team/_workitems/edit/655',
    externalBoardUrl: 'https://dev.azure.com/acme-core/Team/_boards',
    report: {
      summary:
        'Ticket marqué bloqué : la source azdo-team requiert un jeton valide et un label de prérequis infra.',
      changesTitle: 'Prérequis manquants',
      changes: [
        'Jeton azdo-team expiré ou label "bloqué" présent sur le ticket.',
      ],
      checks: [],
    },
    diffFiles: [],
    activity: [
      { id: 'h1', timestamp: '14:31:00', text: 'Ticket synchronisé avec étiquette bloqué' },
    ],
  },
];
