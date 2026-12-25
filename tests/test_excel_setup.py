import os
import sys
import textwrap

import openpyxl
import pytest
from openpyxl.worksheet.table import Table
from test_sources import client as client
from test_sources import repo as repo

from dark_factory import excel_setup
from dark_factory.agents import ask_agent
from dark_factory.config import TrackerConfig
from dark_factory.domain import FactoryError
from dark_factory.excel_file import ExcelFileAdapter


def workbook(path, header, rows, *, table="Backlog", note=None):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Suivi"
    for row in [header, *rows]:
        sheet.append(row)
    if table:
        sheet.add_table(Table(displayName=table, ref=f"A1:{chr(64 + len(header))}{len(rows) + 1}"))
    if note:
        sheet.cell(1, len(header) + 1).value = note
    book.save(path)
    return path


TEAM = (
    ["N°", "Intitulé", "Détails", "État", "Étiquettes", "Responsable"],
    [
        [1, "Ajouter l'export CSV", "Pour la compta", "À faire", "agent", "Ada"],
        [2, "Corriger la page d'accueil", None, "En cours", None, "Bob"],
        [3, "Mettre à jour le logo", None, "Terminé", None, "Ada"],
    ],
)


def test_preview_recognizes_french_headers_and_lists_the_states(tmp_path):
    path = workbook(tmp_path / "suivi.xlsx", *TEAM)
    result = excel_setup.preview(str(path))
    assert result["area"] == {"kind": "table", "name": "Backlog"}
    assert result["tables"] == [{"name": "Backlog", "sheet": "Suivi"}] and result["sheets"] == ["Suivi"]
    assert result["columns"] == {
        "id": "N°",
        "title": "Intitulé",
        "state": "État",
        "description": "Détails",
        "labels": "Étiquettes",
        "assignee": "Responsable",
    }
    assert result["rows"][0] == ["1", "Ajouter l'export CSV", "Pour la compta", "À faire", "agent", "Ada"]
    assert result["total_rows"] == 3
    assert result["distinct"]["État"] == ["À faire", "En cours", "Terminé"]
    assert result["terminal_values"] == ["Terminé"]
    assert [r["code"] for r in result["recommendations"]] == []


def test_values_reveal_the_columns_when_headers_say_nothing(tmp_path):
    header = ["A", "B", "C"]
    rows = [[10, "Refaire le menu principal", "fait"], [11, "Ajouter la recherche globale", "à faire"]]
    result = excel_setup.preview(str(workbook(tmp_path / "x.xlsx", header, rows, table=None)), "Suivi")
    assert result["area"] == {"kind": "sheet", "name": "Suivi"}
    assert {k: v for k, v in result["columns"].items() if v} == {"id": "A", "title": "B", "state": "C"}


def test_missing_columns_are_recommended_then_added_on_request(tmp_path):
    path = workbook(
        tmp_path / "todo.xlsx",
        ["Tâche", "Notes"],
        [["Créer le formulaire", "x"], [None, None], ["Écrire les tests", None]],
    )
    result = excel_setup.preview(str(path))
    codes = {r["code"]: r for r in result["recommendations"]}
    assert set(codes) == {"add_id", "add_state", "add_labels"} and codes["add_labels"]["optional"]
    assert "de 1 à 2" in codes["add_id"]["message"]

    backups = tmp_path / "backups"
    added = excel_setup.add_columns(
        str(path), "", [codes["add_id"]["add"], codes["add_state"]["add"]], backups
    )
    assert added["added"] == ["ID", "Statut"] and added["rows"] == 2
    assert os.path.exists(added["backup"]) and added["backup"].startswith(str(backups))

    book = openpyxl.load_workbook(path)
    sheet = book["Suivi"]
    assert sheet.tables["Backlog"].ref == "A1:D4"
    assert [c.name for c in sheet.tables["Backlog"].tableColumns][-2:] == ["ID", "Statut"]
    assert [[c.value for c in row] for row in sheet["A1:D4"]] == [
        ["Tâche", "Notes", "ID", "Statut"],
        ["Créer le formulaire", "x", 1, "À faire"],
        [None, None, None, None],
        ["Écrire les tests", None, 2, "À faire"],
    ]
    # The source now reads it.
    source = ExcelFileAdapter(
        TrackerConfig(
            kind="excel_file",
            provider={"path": str(path), "title_column": "Tâche", "state_column": "Statut"},
            active_states=["À faire"],
            terminal_states=["Terminé"],
        )
    )
    assert [i.title for i in source.issues(source.load())] == ["Créer le formulaire", "Écrire les tests"]

    with pytest.raises(FactoryError) as error:
        excel_setup.add_columns(str(path), "", [{"role": "id"}], backups)
    assert error.value.code == "column_exists"


def test_writing_is_refused_when_unsafe(tmp_path):
    path = workbook(tmp_path / "t.xlsx", ["Titre"], [["Un"]], note="Ne pas toucher")
    with pytest.raises(FactoryError) as error:
        excel_setup.add_columns(str(path), "", [{"role": "id"}], tmp_path / "b")
    assert error.value.code == "column_not_empty"

    path = workbook(tmp_path / "u.xlsx", ["Titre"], [["Un"]])
    lock = tmp_path / "~$u.xlsx"
    lock.write_text("")
    with pytest.raises(FactoryError) as error:
        excel_setup.add_columns(str(path), "", [{"role": "id"}], tmp_path / "b")
    assert error.value.code == "file_in_use"
    lock.unlink()

    original = excel_setup.open_workbook

    def changed_meanwhile(target, **kwargs):
        book = original(target, **kwargs)
        stat = target.stat()
        os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
        return book

    excel_setup.open_workbook = changed_meanwhile
    try:
        with pytest.raises(FactoryError) as error:
            excel_setup.add_columns(str(path), "", [{"role": "id"}], tmp_path / "b")
    finally:
        excel_setup.open_workbook = original
    assert error.value.code == "file_changed" and not (tmp_path / "b").exists()
    assert openpyxl.load_workbook(path)["Suivi"]["B1"].value is None


def test_agent_answer_is_kept_only_where_it_names_real_columns():
    header = ["N°", "Intitulé", "État"]
    text = (
        'Voici :\n```json\n{"columns": {"id": "n°", "title": "Intitulé", "state": "Statut inventé"},'
        ' "active_states": ["À faire"], "terminal_states": ["Terminé"],'
        ' "new_columns": [{"name": "Statut", "role": "state", "reason": "Pas de statut"},'
        ' {"name": "Priorité", "role": "priority"}], "notes": "Ajoutez un statut."}\n```'
    )
    parsed = excel_setup.parse_agent_answer(text, header)
    assert parsed["columns"] == {
        "id": "N°",
        "title": "Intitulé",
        "state": None,
        "description": None,
        "labels": None,
        "assignee": None,
    }
    assert parsed["new_columns"] == [
        {"name": "Statut", "role": "state", "reason": "Pas de statut"},
        {"name": "Priorité", "role": None, "reason": ""},
    ]
    with pytest.raises(FactoryError):
        excel_setup.parse_agent_answer("Je ne sais pas.", header)


AGENT = textwrap.dedent("""
    import asyncio
    from acp import Agent, InitializeResponse, NewSessionResponse, PromptResponse, run_agent
    from acp.schema import AgentMessageChunk, PermissionOption, TextContentBlock, ToolCallProgress

    class Answer(Agent):
        def on_connect(self, conn):
            self.conn = conn
        async def initialize(self, protocol_version, **kwargs):
            return InitializeResponse(protocol_version=1)
        async def new_session(self, cwd, **kwargs):
            return NewSessionResponse(session_id="ask")
        async def prompt(self, session_id, prompt, **kwargs):
            permission = await self.conn.request_permission(
                session_id, ToolCallProgress(tool_call_id="read"),
                [PermissionOption(option_id="once", name="Once", kind="allow_once")])
            refused = permission.outcome.outcome == "cancelled"
            text = "refused " if refused else "allowed "
            await self.conn.session_update(session_id, AgentMessageChunk(content=TextContentBlock(text=text)))
            await self.conn.session_update(session_id, AgentMessageChunk(
                content=TextContentBlock(text=str(len(prompt[0].text)))))
            return PromptResponse(stop_reason="end_turn")
        async def cancel(self, session_id, **kwargs):
            pass

    asyncio.run(run_agent(Answer()))
""")


async def test_ask_agent_returns_the_text_and_refuses_tools(tmp_path):
    script = tmp_path / "agent.py"
    script.write_text(AGENT)
    answer = await ask_agent([sys.executable, str(script)], dict(os.environ), tmp_path, "abcd", 30)
    assert answer == "refused 4"


def test_routes_preview_ask_and_add(client, tmp_path, monkeypatch):
    path = workbook(tmp_path / "todo.xlsx", ["Tâche"], [["Créer le formulaire"]])
    preview = client.post("/api/v1/sources/excel/preview", json={"path": str(path)})
    assert preview.status_code == 200 and preview.json()["columns"]["title"] == "Tâche"
    assert client.post("/api/v1/sources/excel/preview", json={"path": "relative.xlsx"}).status_code == 400

    asked = {}

    async def ask(profile, prompt, timeout=180):
        asked.update(profile=profile.id, prompt=prompt)
        return '{"columns": {"title": "Tâche"}, "new_columns": [{"name": "ID", "role": "id"}]}'

    monkeypatch.setattr(client.app.state.orchestrator, "ask", ask)
    answer = client.post("/api/v1/sources/excel/agent", json={"path": str(path), "agent": "claude"})
    assert answer.status_code == 200, answer.text
    assert answer.json()["columns"]["title"] == "Tâche" and asked["profile"] == "claude"
    assert "Créer le formulaire" in asked["prompt"]

    settings = client.get("/api/v1/settings").json()
    settings["profiles"].append({"id": "codex", "command": ["custom-acp"]})
    assert client.put("/api/v1/settings", json=settings).status_code == 200
    answer = client.post("/api/v1/sources/excel/agent", json={"path": str(path), "agent": "codex"})
    assert answer.status_code == 200 and asked["profile"] == "codex"

    added = client.post("/api/v1/sources/excel/columns", json={"path": str(path), "add": [{"role": "id"}]})
    assert added.status_code == 200, added.text
    assert added.json()["added"] == ["ID"] and added.json()["preview"]["columns"]["id"] == "ID"
    assert "excel-backups" in added.json()["backup"]


def test_the_header_row_of_a_sheet_can_be_chosen(tmp_path):
    header, rows = ["ID", "Titre", "Statut"], [[1, "Ajouter l'export CSV", "À faire"]]
    path = workbook(tmp_path / "plan.xlsx", ["Planning 2026"], [[None], header, *rows], table=None)
    first = excel_setup.preview(str(path))
    assert first["header"][0] == "Planning 2026" and first["header_row"] == 1
    assert first["top_rows"][2] == header

    chosen = excel_setup.preview(str(path), "", 3)
    assert chosen["header"] == header and chosen["total_rows"] == 1
    assert chosen["columns"]["state"] == "Statut"

    provider = {"path": str(path), "header_row": "3", "title_column": "Titre", "state_column": "Statut"}
    config = TrackerConfig(
        kind="excel_file", provider=provider, active_states=["À faire"], terminal_states=["Terminé"]
    )
    assert [r["title"] for r in ExcelFileAdapter(config).load()] == ["Ajouter l'export CSV"]

    excel_setup.add_columns(str(path), "", [{"role": "labels"}], tmp_path / "backups", 3)
    sheet = openpyxl.load_workbook(path)["Suivi"]
    assert sheet["D3"].value == "Tags" and sheet["D1"].value is None

    with pytest.raises(FactoryError, match="below the last row"):
        excel_setup.preview(str(path), "", 40)


def test_an_excel_table_keeps_its_own_header(tmp_path):
    result = excel_setup.preview(str(workbook(tmp_path / "t.xlsx", *TEAM)), "", 3)
    assert result["header_row"] == 1 and result["header"][0] == "N°" and result["top_rows"] == []
