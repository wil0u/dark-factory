"""Setting up a local Excel source: preview the file, suggest the columns, add the missing ones.

The preview and the suggestions only read the file. Adding a column writes it, only on the
operator's explicit confirmation, after a backup copy kept outside the synchronized folder.
"""

from __future__ import annotations

import json
import re
import shutil
import unicodedata
from datetime import UTC, datetime
from pathlib import Path

from .domain import FactoryError
from .excel_file import SUFFIXES, area_values, locate, open_workbook
from .microsoft import cell_text

ROLES = ("id", "title", "state", "description", "labels", "assignee")
SAMPLE_ROWS = 8
HEADER_CHOICES = 20  # First rows of a sheet offered as the header row.
DISTINCT_LIMIT = 20

# Header names recognized for each role, without accents, lowercase.
SYNONYMS = {
    "id": {"id", "n°", "no", "num", "numero", "ref", "reference", "ticket", "key", "cle", "#", "identifiant"},
    "title": {"titre", "title", "intitule", "sujet", "nom", "resume", "summary", "tache", "task", "libelle"},
    "state": {"statut", "status", "etat", "state", "avancement", "etape", "stage"},
    "description": {
        "description",
        "details",
        "detail",
        "contexte",
        "besoin",
        "desc",
        "commentaire",
        "commentaires",
    },
    "labels": {"tags", "tag", "labels", "label", "etiquettes", "etiquette", "categorie", "categories"},
    "assignee": {"responsable", "assigne", "assigne a", "assignee", "owner", "porteur", "attribue a", "qui"},
}
TERMINAL_WORDS = (
    "termin",
    "fait",
    "done",
    "closed",
    "clos",
    "ferm",
    "resolu",
    "livre",
    "abandon",
    "annul",
    "rejet",
    "complet",
    "fini",
    "cancel",
    "won't",
    "wont",
)
# Columns the operator may ask Dark Factory to add, with the header and the value of existing rows.
ADDABLE = {"id": "ID", "state": "Statut", "labels": "Tags"}


def plain(value) -> str:
    text = unicodedata.normalize("NFKD", cell_text(value)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", text).strip().lower()


def is_terminal(value) -> bool:
    text = plain(value)
    return any(word in text for word in TERMINAL_WORDS)


def check_path(raw: str) -> Path:
    path = Path(str(raw or "").strip().strip('"')).expanduser()
    if not path.is_absolute() or path.suffix.lower() not in SUFFIXES:
        raise FactoryError(
            "tracker_config_error", "The Excel file must be an absolute path to a .xlsx or .xlsm file"
        )
    return path


def column_profile(values: list) -> dict:
    filled = [cell_text(v) for v in values if cell_text(v)]
    distinct = list(dict.fromkeys(filled))
    return {
        "filled": len(filled),
        "distinct": distinct,
        "unique": len(distinct) == len(filled),
        "integers": bool(filled) and all(re.fullmatch(r"\d+", v) for v in filled),
        "length": sum(map(len, filled)) / len(filled) if filled else 0,
    }


def suggest(header: list[str], rows: list[list]) -> dict:
    """Column per role, from the header names first, then from what the values look like."""
    profiles = [
        column_profile([row[i] if i < len(row) else None for row in rows]) for i in range(len(header))
    ]
    result: dict[str, str | None] = dict.fromkeys(ROLES)
    taken = set()
    for role in ROLES:
        for position, name in enumerate(header):
            if position not in taken and name and plain(name).rstrip(" :") in SYNONYMS[role]:
                result[role], taken = name, taken | {position}
                break

    def pick(role, test):
        if result[role]:
            return
        for position, profile in enumerate(profiles):
            if position not in taken and header[position] and profile["filled"] and test(profile):
                result[role] = header[position]
                taken.add(position)
                return

    pick("id", lambda p: p["unique"] and p["integers"])
    pick("state", lambda p: len(p["distinct"]) <= 10 and any(is_terminal(v) for v in p["distinct"]))
    pick("title", lambda p: p["length"] >= 8 and not p["integers"])
    return result


def recommendations(header: list[str], rows: list[list], columns: dict) -> list[dict]:
    """What is missing or doubtful, and the columns Dark Factory can add on confirmation."""
    result = []
    index = {name.lower(): i for i, name in enumerate(header) if name}

    def values(role):
        position = index.get((columns.get(role) or "").lower())
        return (
            []
            if position is None
            else [cell_text(row[position]) if position < len(row) else "" for row in rows]
        )

    filled_rows = [row for row in rows if any(cell_text(v) for v in row)]
    if not columns.get("id"):
        result.append(
            {
                "code": "add_id",
                "message": "Aucune colonne d'identifiant : ajoutez une colonne ID, numérotée de 1 à "
                f"{len(filled_rows)} pour les lignes existantes.",
                "add": {"role": "id", "name": ADDABLE["id"]},
            }
        )
    else:
        ids = values("id")
        blank = sum(1 for v, row in zip(ids, rows, strict=False) if not v and any(cell_text(x) for x in row))
        duplicated = sorted({v for v in ids if v and ids.count(v) > 1})
        if blank:
            result.append({"code": "blank_ids", "message": f"{blank} ligne(s) sans ID seront ignorées."})
        if duplicated:
            shown = ", ".join(duplicated[:5]) + ("…" if len(duplicated) > 5 else "")
            result.append(
                {"code": "duplicate_ids", "message": f"IDs en double, ces lignes seront ignorées : {shown}."}
            )
    if not columns.get("title"):
        result.append({"code": "no_title", "message": "Choisissez la colonne qui sert de titre au ticket."})
    if not columns.get("state"):
        result.append(
            {
                "code": "add_state",
                "message": "Aucune colonne de statut : ajoutez une colonne Statut, à « À faire » pour les lignes existantes.",
                "add": {"role": "state", "name": ADDABLE["state"], "value": "À faire"},
            }
        )
    if not columns.get("labels"):
        result.append(
            {
                "code": "add_labels",
                "message": "Optionnel : une colonne Tags permet de choisir les lignes confiées à l'agent (ex. agent-ready).",
                "add": {"role": "labels", "name": ADDABLE["labels"]},
                "optional": True,
            }
        )
    return result


def preview(raw_path: str, table: str = "", header_row: int | None = None) -> dict:
    """What the form shows once a path is typed: areas, header, sample rows, suggestions."""
    path = check_path(raw_path)
    workbook = open_workbook(path)
    try:
        tables = [
            {"name": name, "sheet": sheet.title} for sheet in workbook.worksheets for name in sheet.tables
        ]
        sheets = [sheet.title for sheet in workbook.worksheets]
        sheet, found, bounds = locate(workbook, table, path.name, header_row)
        values = area_values(sheet, bounds)
        top_rows = (
            []
            if found
            else [
                [cell_text(v)[:40] for v in row]
                for row in sheet.iter_rows(max_row=min(sheet.max_row, HEADER_CHOICES), values_only=True)
            ]
        )
    finally:
        workbook.close()
    header = [cell_text(v) for v in values[0]] if values else []
    rows = values[1:]
    columns = suggest(header, rows)
    distinct = {}
    for position, name in enumerate(header):
        profile = column_profile([row[position] if position < len(row) else None for row in rows])
        if name and 0 < len(profile["distinct"]) <= DISTINCT_LIMIT:
            distinct[name] = profile["distinct"]
    return {
        "file": path.name,
        "modified": datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(),
        "tables": tables,
        "sheets": sheets,
        "area": {"kind": "table" if found else "sheet", "name": found.displayName if found else sheet.title},
        "header_row": bounds[0],
        "top_rows": top_rows,
        "header": header,
        "rows": [[cell_text(v)[:200] for v in row] for row in rows[:SAMPLE_ROWS]],
        "total_rows": sum(1 for row in rows if any(cell_text(v) for v in row)),
        "columns": columns,
        "distinct": distinct,
        "terminal_values": sorted({v for vs in distinct.values() for v in vs if is_terminal(v)}),
        "recommendations": recommendations(header, rows, columns),
    }


def add_columns(
    raw_path: str, table: str, additions: list[dict], backups: Path, header_row: int | None = None
) -> dict:
    """Appends columns to the right of the area, filled for the existing rows. Never overwrites a cell.

    Refused while Excel has the file open on this computer, or when the file changed since it was read.
    A copy of the file is kept in `backups` first.
    """
    path = check_path(raw_path)
    if (path.parent / f"~${path.name}").exists():
        raise FactoryError(
            "file_in_use", "Le fichier est ouvert dans Excel sur ce poste : fermez-le, puis réessayez."
        )
    additions = [a for a in additions if a.get("role") in ADDABLE]
    if not additions:
        raise FactoryError("invalid_request", "Nothing to add")
    before = path.stat()
    workbook = open_workbook(path, data_only=False)
    try:
        sheet, found, (min_row, min_col, max_row, max_col) = locate(workbook, table, path.name, header_row)
        header = [cell_text(sheet.cell(min_row, c).value) for c in range(min_col, max_col + 1)]
        existing = {name.lower() for name in header if name}
        last = max_row
        while last > min_row and all(
            sheet.cell(last, c).value in (None, "") for c in range(min_col, max_col + 1)
        ):
            last -= 1
        filled = [
            r
            for r in range(min_row + 1, last + 1)
            if any(sheet.cell(r, c).value not in (None, "") for c in range(min_col, max_col + 1))
        ]
        added = []
        for offset, addition in enumerate(additions, start=1):
            name = str(addition.get("name") or ADDABLE[addition["role"]]).strip()[:100]
            if name.lower() in existing:
                raise FactoryError("column_exists", f"La colonne {name!r} existe déjà.")
            column = max_col + offset
            if any(sheet.cell(r, column).value not in (None, "") for r in range(min_row, max_row + 1)):
                raise FactoryError(
                    "column_not_empty", "La colonne à droite des données n'est pas vide : rien n'a été écrit."
                )
            sheet.cell(min_row, column).value = name
            for number, row in enumerate(filled, start=1):
                if addition["role"] == "id":
                    sheet.cell(row, column).value = number
                elif addition.get("value"):
                    sheet.cell(row, column).value = str(addition["value"])[:200]
            existing.add(name.lower())
            added.append(name)
        if found is not None:
            from openpyxl.utils import get_column_letter
            from openpyxl.worksheet.table import TableColumn

            start = found.ref.split(":")[0]
            found.ref = f"{start}:{get_column_letter(max_col + len(added))}{max_row}"
            for name in added:
                found.tableColumns.append(TableColumn(id=len(found.tableColumns) + 1, name=name))
            if found.autoFilter is not None:
                found.autoFilter.ref = found.ref
        now = path.stat()
        if (now.st_mtime_ns, now.st_size) != (before.st_mtime_ns, before.st_size):
            raise FactoryError(
                "file_changed", "Le fichier vient d'être modifié : rechargez l'aperçu, puis réessayez."
            )
        backups.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = backups / f"{path.stem}-{stamp}{path.suffix}"
        shutil.copy2(path, backup)
        workbook.save(path)
    finally:
        workbook.close()
    return {"added": added, "rows": len(filled), "backup": str(backup)}


def agent_prompt(header: list[str], rows: list[list], file_name: str) -> str:
    sample = [dict(zip(header, row, strict=False)) for row in rows[:10]]
    return (
        "Tu configures une source de tickets dans Dark Factory : chaque ligne d'un fichier Excel devient "
        "un ticket qu'un agent de code implémente. Voici l'en-tête et un échantillon du fichier "
        f"{file_name!r} (JSON) :\n\n"
        + json.dumps({"header": header, "rows": sample}, ensure_ascii=False, default=str)[:12000]
        + "\n\nRéponds uniquement par un objet JSON, sans texte autour, de cette forme :\n"
        '{"columns": {"id": <nom de colonne ou null>, "title": ..., "state": ..., "description": ..., '
        '"labels": ..., "assignee": ...}, "active_states": [<valeurs de statut à traiter>], '
        '"terminal_states": [<valeurs de statut terminées>], "new_columns": [{"name": "...", '
        '"role": "id|state|labels|autre", "reason": "..."}], "notes": "<conseils courts, en français>"}\n'
        "Les noms de colonnes doivent être exactement ceux de l'en-tête. N'utilise aucun outil."
    )


def parse_agent_answer(text: str, header: list[str]) -> dict:
    """The agent's JSON, kept only where it names real columns and known roles."""
    match = re.search(r"\{.*\}", text or "", flags=re.S)
    try:
        data = json.loads(match.group(0)) if match else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise FactoryError("agent_answer_invalid", "L'agent n'a pas répondu dans le format attendu.")
    names = {name.lower(): name for name in header if name}
    columns = {}
    for role in ROLES:
        value = (data.get("columns") or {}).get(role)
        columns[role] = names.get(str(value).lower()) if value else None

    def strings(key, limit=20):
        values = data.get(key) or []
        return (
            [str(v)[:100] for v in values if isinstance(v, (str, int, float))][:limit]
            if isinstance(values, list)
            else []
        )

    new_columns = []
    for item in data.get("new_columns") or []:
        if isinstance(item, dict) and item.get("name"):
            role = item.get("role") if item.get("role") in ADDABLE else None
            new_columns.append(
                {
                    "name": str(item["name"])[:100],
                    "role": role,
                    "reason": str(item.get("reason") or "")[:300],
                }
            )
    return {
        "columns": columns,
        "active_states": strings("active_states"),
        "terminal_states": strings("terminal_states"),
        "new_columns": new_columns[:5],
        "notes": str(data.get("notes") or "")[:1000],
    }


def sample(
    raw_path: str, table: str = "", header_row: int | None = None
) -> tuple[str, list[str], list[list]]:
    path = check_path(raw_path)
    workbook = open_workbook(path)
    try:
        sheet, _, bounds = locate(workbook, table, path.name, header_row)
        values = area_values(sheet, bounds)
    finally:
        workbook.close()
    header = [cell_text(v) for v in values[0]] if values else []
    rows = [[cell_text(v)[:200] for v in row] for row in values[1:11]]
    return path.name, header, rows
