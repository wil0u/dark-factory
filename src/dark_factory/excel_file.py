"""Excel workbook on this computer, typically a SharePoint file synchronized by OneDrive. Read-only.

OneDrive keeps the local copy up to date in both directions: the team edits the file in SharePoint or
Excel, Dark Factory reads the synchronized copy at each poll. It never writes to it, so no change can
conflict with the team's edits.
"""

from __future__ import annotations

import asyncio
import getpass
import logging
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from .config import TrackerConfig, normalize
from .domain import FactoryError, Issue, digest
from .microsoft import cell_text, plain_text, split_labels, table_header, table_records

log = logging.getLogger(__name__)

SUFFIXES = {".xlsx", ".xlsm"}


def read_table(path: Path, name: str) -> list[list]:
    """Values of a table (header row first): an Excel table by name, else a sheet by name.

    Without a name: the workbook's only table, else the first sheet.
    """
    import openpyxl  # Loaded with the first local Excel source only.

    try:
        # data_only: the values Excel computed and saved, never the formulas themselves.
        workbook = openpyxl.load_workbook(path, data_only=True)
    except FileNotFoundError as exc:
        raise FactoryError(
            "source_file_missing", f"Excel file not found: {path}. Is OneDrive running?", retryable=True
        ) from exc
    except (zipfile.BadZipFile, KeyError, OSError, EOFError) as exc:
        # OneDrive may be replacing the file right now: the next poll reads it again.
        raise FactoryError(
            "source_file_unreadable", f"Excel file cannot be read right now: {path.name}", retryable=True
        ) from exc
    try:
        tables = {
            table_name.lower(): (sheet, sheet.tables[table_name].ref)
            for sheet in workbook.worksheets
            for table_name in sheet.tables
        }
        wanted = name.strip().lower()
        if wanted in tables:
            sheet, ref = tables[wanted]
            return [[cell.value for cell in row] for row in sheet[ref]]
        sheets = {sheet.title.lower(): sheet for sheet in workbook.worksheets}
        if wanted and wanted not in sheets:
            raise FactoryError("tracker_config_error", f"No table or sheet named {name!r} in {path.name}")
        if not wanted and len(tables) == 1:
            sheet, ref = next(iter(tables.values()))
            return [[cell.value for cell in row] for row in sheet[ref]]
        sheet = sheets[wanted] if wanted else workbook.worksheets[0]
        rows = [list(row) for row in sheet.iter_rows(values_only=True)]
        while rows and all(value in (None, "") for value in rows[-1]):
            rows.pop()
        return rows
    finally:
        workbook.close()


class ExcelFileAdapter:
    """Rows of an Excel table or sheet in a local file. One row, one ticket, named by its ID column."""

    PREFIX = "XLF"
    can_create = False  # Read-only: tickets are added in Excel, by the team.

    def __init__(self, config: TrackerConfig, secrets=None, transport=None):
        self.config, self.provider = config, config.provider
        raw = str(self.provider.get("path") or "").strip()
        if not raw:
            raise FactoryError("tracker_config_error", "Missing provider configuration: path")
        self.path = Path(raw).expanduser()
        if not self.path.is_absolute() or self.path.suffix.lower() not in SUFFIXES:
            raise FactoryError(
                "tracker_config_error", "The Excel file must be an absolute path to a .xlsx or .xlsm file"
            )
        self.table = str(self.provider.get("table") or "").strip()
        self.columns = {
            role: str(self.provider.get(f"{role}_column") or default).strip()
            for role, default in (
                ("id", "ID"),
                ("title", "Title"),
                ("description", "Description"),
                ("state", "Status"),
                ("labels", ""),
                ("assignee", ""),
            )
        }
        # Who "I" am in the assignee column: names or e-mails as the team writes them.
        self.me = {name.lower() for name in split_labels(self.provider.get("me") or "")}
        if self.columns["assignee"] and not self.me:
            raise FactoryError(
                "tracker_config_error", "With an assignee column, give your name or e-mail as written in it"
            )
        self.instance = digest([self.PREFIX, str(self.path).lower(), self.table.lower()])[:12]
        self._cache = None  # (modification time, size, rows): the file is parsed again only when it changes.

    def required(self, role) -> bool:
        return role in {"id", "title", "state"} or bool(self.provider.get(f"{role}_column"))

    async def current_user(self):
        names = sorted(self.me)
        return {"id": "local", "name": names[0] if names else getpass.getuser()}

    async def boards(self):
        stat = await asyncio.to_thread(self.stat)
        modified = datetime.fromtimestamp(stat.st_mtime, UTC).astimezone().strftime("%d/%m/%Y %H:%M")
        name = self.path.name + (f" · {self.table}" if self.table else "")
        return [{"id": str(self.path), "name": f"{name} (modifié le {modified})"}]

    def stat(self):
        try:
            return self.path.stat()
        except FileNotFoundError as exc:
            raise FactoryError(
                "source_file_missing",
                f"Excel file not found: {self.path}. Is OneDrive running?",
                retryable=True,
            ) from exc

    def load(self):
        stat = self.stat()
        key = (stat.st_mtime_ns, stat.st_size)
        if self._cache is None or self._cache[0] != key:
            values = read_table(self.path, self.table)
            if not values:
                raise FactoryError("tracker_payload_error", f"{self.path.name} has no header row")
            header, index = table_header(values[0], self.columns, self.required)
            self._cache = (key, table_records(index, values[1:], self.columns))
        return self._cache[1]

    async def records(self):
        return await asyncio.to_thread(self.load)

    def to_issue(self, record):
        names = {name.lower() for name in split_labels(record["assignee"])}
        assigned = bool(self.columns["assignee"])
        mine = not assigned or bool(names & self.me)
        labels = split_labels(record["labels"])
        wanted = normalize(self.provider.get("active_labels", []))
        return Issue(
            id=f"xlf:{self.instance}:{record['id']}",
            identifier=f"{self.PREFIX}-{self.instance}-{record['id']}",
            title=cell_text(record["title"]),
            state=cell_text(record["state"]),
            description=plain_text(record["description"]),
            dispatchable=mine and (not wanted or bool(wanted & normalize(labels))),
            assignee_id="local" if mine and assigned else None,
            labels=labels,
            native_ref={"id": record["id"], "row": record["row"]},
        )

    def issues(self, records, *, strict=False):
        result = []
        for record in records:
            try:
                result.append(self.to_issue(record))
            except (ValueError, TypeError) as exc:
                if strict:
                    raise FactoryError("tracker_payload_error", "Requested issue is malformed") from exc
                log.warning("Omitted malformed Excel row")
        return result

    async def fetch_issues_by_states(self, states):
        if not states:
            return []
        wanted = normalize(states)
        return [issue for issue in self.issues(await self.records()) if issue.state.lower() in wanted]

    async def fetch_issues_by_ids(self, ids):
        if not ids:
            return []
        natives = set()
        for identifier in set(ids):
            prefix, _, rest = identifier.partition(":")
            instance, _, native = rest.partition(":")
            if prefix != "xlf" or instance != self.instance or not native:
                raise FactoryError("invalid_issue_id", "Issue belongs to another provider instance")
            natives.add(native)
        records = [record for record in await self.records() if record["id"] in natives]
        return self.issues(records, strict=True)

    async def close(self):
        pass
