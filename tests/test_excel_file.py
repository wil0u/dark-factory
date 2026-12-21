import os

import openpyxl
import pytest
from openpyxl.worksheet.table import Table
from test_sources import client as client
from test_sources import repo as repo

from dark_factory.config import TrackerConfig, Workflow
from dark_factory.domain import FactoryError
from dark_factory.excel_file import ExcelFileAdapter
from dark_factory.trackers import build_tracker

HEADER = ["ID", "Titre", "Description", "Statut", "Tags", "Responsable"]
ROWS = [
    [12, "Ajouter l'export", "Export CSV", "À faire", "agent; urgent", "ada@contoso.com"],
    [13, "Corriger la page", None, "Terminé", None, None],
    [None, "Ligne sans ID", None, "À faire", None, None],
    [14, "Pour Bob", None, "À faire", None, "Bob"],
]


def workbook(path, rows=ROWS, *, table="Tickets", sheet="Backlog", offset=0):
    """A workbook with a first sheet of notes, then the tickets, as a table when `table` is set."""
    book = openpyxl.Workbook()
    book.active.title = "Notes"
    book.active["A1"] = "Lisez-moi"
    tickets = book.create_sheet(sheet)
    for _ in range(offset):
        tickets.append([])
    for row in [HEADER, *rows]:
        tickets.append(row)
    if table:
        first, last = offset + 1, offset + 1 + len(rows)
        tickets.add_table(Table(displayName=table, ref=f"A{first}:F{last}"))
    book.save(path)
    return path


def adapter(path, **provider):
    provider = {"path": str(path), "title_column": "Titre", "state_column": "Statut", **provider}
    return build_tracker(
        TrackerConfig(
            kind="excel_file", provider=provider, active_states=["À faire"], terminal_states=["Terminé"]
        ),
        secrets=None,
    )


async def test_rows_of_a_named_table_become_read_only_tickets(tmp_path):
    source = adapter(workbook(tmp_path / "tickets.xlsx", offset=2), table="tickets", labels_column="Tags")
    assert isinstance(source, ExcelFileAdapter) and not source.can_create
    issues = await source.fetch_issues_by_states(["à faire"])
    assert [issue.title for issue in issues] == ["Ajouter l'export", "Pour Bob"]
    first = issues[0]
    assert first.id == f"xlf:{source.instance}:12" and first.identifier == f"XLF-{source.instance}-12"
    assert first.labels == ["agent", "urgent"] and first.description == "Export CSV"
    assert all(issue.dispatchable for issue in issues) and first.assignee_id is None
    assert await source.fetch_issues_by_ids([first.id]) == [first]
    assert not hasattr(source, "assign_to_me") and not hasattr(source, "create_issue")
    assert (await source.boards())[0]["name"].startswith("tickets.xlsx · tickets (modifié le ")


async def test_a_sheet_by_name_or_the_only_table_without_a_name(tmp_path):
    plain = workbook(tmp_path / "plain.xlsx", table=None)
    assert len(await adapter(plain, table="Backlog").fetch_issues_by_states(["À faire"])) == 2
    # Without a name and without a table: the first sheet, here the notes, which lack the columns.
    with pytest.raises(FactoryError) as error:
        await adapter(plain).fetch_issues_by_states(["À faire"])
    assert error.value.code == "tracker_config_error"
    only_table = workbook(tmp_path / "table.xlsx")
    assert len(await adapter(only_table).fetch_issues_by_states(["À faire"])) == 2
    with pytest.raises(FactoryError) as error:
        await adapter(only_table, table="Absent").fetch_issues_by_states(["À faire"])
    assert "Absent" in error.value.message


async def test_assignee_column_matches_my_names_and_the_label_filter(tmp_path):
    path = workbook(tmp_path / "tickets.xlsx")
    source = adapter(
        path,
        assignee_column="Responsable",
        me="Ada Lovelace, ADA@contoso.com",
        labels_column="Tags",
        active_labels=["agent"],
    )
    issues = {issue.title: issue for issue in await source.fetch_issues_by_states(["À faire"])}
    assert issues["Ajouter l'export"].dispatchable and issues["Ajouter l'export"].assignee_id == "local"
    assert not issues["Pour Bob"].dispatchable and issues["Pour Bob"].assignee_id is None
    assert (await source.current_user())["name"] == "ada lovelace"
    with pytest.raises(FactoryError):
        adapter(path, assignee_column="Responsable")  # Who am I in this column?


async def test_changes_made_by_onedrive_are_read_at_the_next_poll(tmp_path):
    path = workbook(tmp_path / "tickets.xlsx")
    source = adapter(path)
    assert len(await source.fetch_issues_by_states(["À faire"])) == 2
    workbook(path, [*ROWS, [15, "Nouveau", None, "À faire", None, None]])
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    assert [i.title for i in await source.fetch_issues_by_states(["À faire"])][-1] == "Nouveau"


async def test_missing_or_partial_file_is_retried_and_bad_paths_are_refused(tmp_path):
    path = tmp_path / "tickets.xlsx"
    with pytest.raises(FactoryError) as error:
        await adapter(path).fetch_issues_by_states(["À faire"])
    assert error.value.code == "source_file_missing" and error.value.retryable
    path.write_bytes(b"PK\x03\x04 being written by OneDrive")
    with pytest.raises(FactoryError) as error:
        await adapter(path).fetch_issues_by_states(["À faire"])
    assert error.value.code == "source_file_unreadable" and error.value.retryable
    for bad in ("relative/tickets.xlsx", str(tmp_path / "tickets.csv")):
        with pytest.raises(FactoryError):
            adapter(bad)
    with pytest.raises(FactoryError) as error:
        await adapter(workbook(tmp_path / "ok.xlsx")).fetch_issues_by_ids(["xl:other:12"])
    assert error.value.code == "invalid_issue_id"


def test_source_is_created_without_any_secret(client, repo, tmp_path):
    path = workbook(tmp_path / "tickets.xlsx")
    draft = {
        "id": "backlog",
        "kind": "excel_file",
        "repository": str(repo),
        "base_ref": "dev",
        "provider": {
            "path": str(path),
            "table": "Tickets",
            "title_column": "Titre",
            "state_column": "Statut",
        },
        "active_states": ["À faire"],
        "terminal_states": ["Terminé"],
    }
    checked = client.post("/api/v1/sources/check", json=draft)
    assert checked.status_code == 200, checked.text
    assert checked.json()["issues"] == 2 and checked.json()["dispatchable"] == 2

    created = client.post("/api/v1/sources", json=draft)
    assert created.status_code == 200, created.text
    tracker = Workflow(tmp_path / "data" / "workflows" / "backlog.md").config.tracker
    assert "token_ref" not in tracker.provider and tracker.provider["path"] == str(path)
    assert client.app.state.orchestrator.secrets.values == {}
    assert client.get("/api/v1/secrets").json() == []
    summary = client.get("/api/v1/state").json()["sources"][0]
    assert (summary["kind"], summary["remote"], summary["secret"]) == (
        "excel_file",
        "tickets.xlsx · Tickets",
        None,
    )

    github = {**draft, "id": "gh", "kind": "github", "provider": {"repository": "octo/app"}}
    refused = client.post("/api/v1/sources", json=github)
    assert refused.status_code == 400 and "secret name" in refused.text
