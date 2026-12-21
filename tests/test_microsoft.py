from urllib.parse import parse_qs

import httpx
import pytest
from conftest import json_body, response

from dark_factory.config import TrackerConfig
from dark_factory.domain import FactoryError
from dark_factory.microsoft import (
    ExcelAdapter,
    SharePointListAdapter,
    poll_device_login,
    share_id,
    site_path,
    start_device_login,
)
from dark_factory.sources import SourceDraft
from dark_factory.trackers import build_tracker

CLIENT = "11111111-2222-3333-4444-555555555555"
ME = {
    "id": "u1",
    "displayName": "Ada Lovelace",
    "mail": "ada@contoso.com",
    "userPrincipalName": "ada@contoso.com",
}


class VaultSecrets:
    def __init__(self):
        self.saved = {}

    def resolve(self, reference):
        return "refresh-1"

    def save(self, name, value):
        self.saved[name] = value


def token_endpoint(request, calls):
    form = parse_qs(request.content.decode())
    calls.append(form)
    assert "Authorization" not in request.headers
    assert form["client_id"] == [CLIENT] and form["grant_type"] == ["refresh_token"]
    return response(
        request, {"access_token": f"access-{len(calls)}", "expires_in": 3600, "refresh_token": "refresh-2"}
    )


def config(kind, **provider):
    return TrackerConfig(
        kind=kind,
        provider={"client_id": CLIENT, "tenant": "contoso.com", "token_ref": "keyring:m365-test", **provider},
        active_states=["À faire"],
        terminal_states=["Terminé"],
    )


# Excel


HEADER = ["ID", "Titre", "Description", "Statut", "Tags", "Responsable"]


class Workbook:
    def __init__(self, rows):
        self.rows = [list(row) for row in rows]
        self.tokens, self.writes = [], []

    def handler(self, request):
        url, path = str(request.url), request.url.path
        if request.url.host == "login.microsoftonline.com":
            return token_endpoint(request, self.tokens)
        assert request.headers["Authorization"].startswith("Bearer access-")
        if path == "/v1.0/me":
            return response(request, ME)
        if path == "/v1.0/sites/contoso.sharepoint.com:/sites/Equipe:/drive/root:/Backlog/tickets.xlsx":
            return response(
                request,
                {
                    "id": "item1",
                    "name": "tickets.xlsx",
                    "webUrl": "https://x/tickets.xlsx",
                    "parentReference": {"driveId": "drive1"},
                },
            )
        root = "/v1.0/drives/drive1/items/item1/workbook/tables/Tickets"
        if path == root + "/range":
            return response(request, {"values": [HEADER, *self.rows]})
        if request.method == "PATCH" and path.startswith(root + "/rows/itemAt"):
            index = int(url.split("index=")[1].split(")")[0])
            values = json_body(request)["values"][0]
            self.writes.append((index, values))
            self.rows[index] = [
                old if new is None else new for old, new in zip(self.rows[index], values, strict=True)
            ]
            return response(request, {})
        if request.method == "POST" and path == root + "/rows":
            self.rows.append(json_body(request)["values"][0])
            return response(request, {}, 201)
        raise AssertionError(url)


def excel(book, secrets=None, **provider):
    provider = {
        "site": "https://contoso.sharepoint.com/sites/Equipe",
        "file": "Backlog/tickets.xlsx",
        "table": "Tickets",
        "title_column": "Titre",
        "state_column": "Statut",
        "labels_column": "Tags",
        **provider,
    }
    return ExcelAdapter(
        config("m365_excel", **provider), secrets or VaultSecrets(), httpx.MockTransport(book.handler)
    )


ROWS = [
    [12.0, "Ajouter l'export", "<div>Export <b>CSV</b></div>", "À faire", "agent; urgent", "ada@contoso.com"],
    [13.0, "Corriger la page", "", "Terminé", "", ""],
    ["", "Ligne sans ID", "", "À faire", "", ""],
    [14.0, "Doublon A", "", "À faire", "", ""],
    [14.0, "Doublon B", "", "À faire", "", ""],
    [15.0, "Pour Bob", "", "À faire", "", "bob@contoso.com"],
]


async def test_excel_rows_become_tickets_and_the_rotated_token_is_saved():
    secrets, book = VaultSecrets(), Workbook(ROWS)
    adapter = excel(book, secrets)
    issues = await adapter.fetch_issues_by_states(["à faire"])
    assert [issue.title for issue in issues] == ["Ajouter l'export", "Pour Bob"]
    first = issues[0]
    assert first.id == f"xl:{adapter.instance}:12" and first.identifier == f"XL-{adapter.instance}-12"
    assert first.description == "Export CSV" and first.labels == ["agent", "urgent"]
    # Without an assignee column, every row is the user's.
    assert all(issue.dispatchable for issue in issues) and first.assignee_id is None
    assert secrets.saved == {"m365-test": "refresh-2"}
    assert len(book.tokens) == 1  # The access token is reused until it expires.
    assert await adapter.fetch_issues_by_ids([first.id]) == [first]
    await adapter.close()


async def test_excel_assignee_column_and_label_filter():
    book = Workbook(ROWS)
    adapter = excel(book, assignee_column="Responsable", active_labels=["agent"])
    issues = {issue.title: issue for issue in await adapter.fetch_issues_by_states(["À faire"])}
    assert issues["Ajouter l'export"].dispatchable and issues["Ajouter l'export"].assignee_id == "u1"
    assert not issues["Pour Bob"].dispatchable and not issues["Pour Bob"].unassigned
    await adapter.close()


async def test_excel_assignment_finds_the_row_again_and_writes_only_its_cell():
    book = Workbook([[20, "Libre", "", "À faire", "", ""]])
    adapter = excel(book, assignee_column="Responsable")
    [issue] = await adapter.fetch_issues_by_states(["À faire"])
    assert issue.unassigned and not issue.dispatchable
    book.rows.insert(0, [19, "Ajoutée entre-temps", "", "À faire", "", ""])
    assigned = await adapter.assign_to_me(issue)
    assert assigned.assignee_id == "u1" and assigned.dispatchable
    assert book.writes == [(1, [None, None, None, None, None, "ada@contoso.com"])]
    await adapter.close()


async def test_excel_create_issue_appends_the_next_id():
    book = Workbook(ROWS)
    adapter = excel(book, assignee_column="Responsable", active_labels=["agent"])
    issue = await adapter.create_issue("Nouveau", "Détails", ["ui"])
    assert issue.id == f"xl:{adapter.instance}:16" and issue.state == "À faire"
    assert book.rows[-1] == [16, "Nouveau", "Détails", "À faire", "ui, agent", "ada@contoso.com"]
    assert issue.labels == ["agent", "ui"] and issue.dispatchable
    await adapter.close()


async def test_excel_missing_column_and_foreign_ids_fail_clearly():
    adapter = excel(Workbook(ROWS), state_column="État")
    with pytest.raises(FactoryError) as error:
        await adapter.fetch_issues_by_states(["À faire"])
    assert error.value.code == "tracker_config_error" and "État" in error.value.message
    adapter = excel(Workbook(ROWS))
    with pytest.raises(FactoryError) as error:
        await adapter.fetch_issues_by_ids(["gh:abc:1:2"])
    assert error.value.code == "invalid_issue_id"
    await adapter.close()


async def test_excel_shared_link_is_resolved_through_the_shares_api():
    link = "https://contoso.sharepoint.com/:x:/r/sites/Equipe/Documents/tickets.xlsx?d=abc&web=1"
    seen = []

    def handler(request):
        seen.append(request.url.path)
        if request.url.path == f"/v1.0/shares/{share_id(link)}/driveItem":
            return response(request, {"id": "item1", "parentReference": {"driveId": "drive1"}})
        return Workbook(ROWS).handler(request)

    adapter = ExcelAdapter(
        config("m365_excel", file=link, table="Tickets", title_column="Titre", state_column="Statut"),
        VaultSecrets(),
        httpx.MockTransport(handler),
    )
    assert len(await adapter.fetch_issues_by_states(["À faire"])) == 2
    assert f"/v1.0/shares/{share_id(link)}/driveItem" in seen
    await adapter.close()


async def test_expired_sign_in_and_revoked_access_token():
    def expired(request):
        return response(request, {"error": "invalid_grant"}, 400)

    adapter = excel(Workbook(ROWS))
    adapter.client = httpx.AsyncClient(transport=httpx.MockTransport(expired))
    with pytest.raises(FactoryError) as error:
        await adapter.current_user()
    assert error.value.code == "tracker_auth_error" and "sign in again" in error.value.message

    book, refused = Workbook(ROWS), []

    def revoked(request):
        if request.url.path == "/v1.0/me" and not refused:
            refused.append(True)
            return response(request, {"error": {"code": "InvalidAuthenticationToken"}}, 401)
        return book.handler(request)

    adapter = excel(book)
    adapter.client = httpx.AsyncClient(transport=httpx.MockTransport(revoked))
    assert (await adapter.current_user())["name"] == "Ada Lovelace"
    assert len(book.tokens) == 2
    await adapter.close()


# SharePoint list


COLUMNS = [
    {"name": "Title", "displayName": "Titre"},
    {"name": "Statut", "displayName": "Statut", "choice": {"allowMultipleValues": False}},
    {"name": "Etiquettes", "displayName": "Étiquettes", "choice": {"allowMultipleValues": True}},
    {"name": "AssignedTo", "displayName": "Assigné à", "personOrGroup": {}},
    {"name": "Details", "displayName": "Description"},
]


def list_item(id, title, state, **fields):
    return {
        "id": str(id),
        "webUrl": f"https://contoso.sharepoint.com/sites/Equipe/Lists/Backlog/DispForm.aspx?ID={id}",
        "lastModifiedDateTime": "2026-12-01T10:00:00Z",
        "fields": {"Title": title, "Statut": state, **fields},
    }


class SharePoint:
    def __init__(self, items):
        self.items = {item["id"]: item for item in items}
        self.tokens, self.writes = [], []

    def handler(self, request):
        path = request.url.path
        if request.url.host == "login.microsoftonline.com":
            return token_endpoint(request, self.tokens)
        if path == "/v1.0/me":
            return response(request, ME)
        if path == "/v1.0/sites/contoso.sharepoint.com:/sites/Equipe:":
            return response(request, {"id": "site1"})
        if path == "/v1.0/sites/site1/lists":
            return response(
                request,
                {
                    "value": [
                        {"id": "l0", "displayName": "Documents"},
                        {
                            "id": "l1",
                            "name": "Backlog",
                            "displayName": "Tickets équipe",
                            "webUrl": "https://x/Lists/Backlog",
                        },
                    ]
                },
            )
        if path == "/v1.0/sites/site1/lists/l1/columns":
            return response(request, {"value": COLUMNS})
        if path == "/v1.0/sites/site1/lists/User Information List/items":
            assert request.headers["Prefer"] == "HonorNonIndexedQueriesWarningMayFailRandomly"
            assert request.url.params["$filter"] == "fields/EMail eq 'ada@contoso.com'"
            return response(request, {"value": [{"id": "7"}]})
        if path == "/v1.0/sites/site1/lists/l1/items" and request.method == "GET":
            values = list(self.items.values())
            if "$skiptoken" not in str(request.url):
                return response(
                    request,
                    {
                        "value": values[:1],
                        "@odata.nextLink": "https://graph.microsoft.com/v1.0/sites/site1/lists/l1/items?$expand=fields&$skiptoken=2",
                    },
                )
            return response(request, {"value": values[1:]})
        if path == "/v1.0/sites/site1/lists/l1/items" and request.method == "POST":
            fields = json_body(request)["fields"]
            self.writes.append(fields)
            item = list_item(99, fields["Title"], fields["Statut"], **fields)
            self.items["99"] = item
            return response(request, {"id": "99"}, 201)
        if path.startswith("/v1.0/sites/site1/lists/l1/items/"):
            native = path.split("/items/")[1].split("/")[0]
            if native not in self.items:
                return response(request, {}, 404)
            if request.method == "PATCH":
                fields = json_body(request)
                self.writes.append(fields)
                self.items[native]["fields"].update({k: v for k, v in fields.items() if "@" not in k})
                return response(request, {})
            return response(request, self.items[native])
        raise AssertionError(str(request.url))


def sharepoint(server, **provider):
    provider = {
        "list": "https://contoso.sharepoint.com/sites/Equipe/Lists/Backlog/AllItems.aspx",
        "title_column": "Titre",
        "state_column": "Statut",
        "labels_column": "Étiquettes",
        "assignee_column": "Assigné à",
        **provider,
    }
    return SharePointListAdapter(
        config("m365_list", **provider), VaultSecrets(), httpx.MockTransport(server.handler)
    )


ITEMS = [
    list_item(
        1,
        "Mine",
        "À faire",
        Details="<p>Faire &amp; vérifier</p>",
        Etiquettes=["agent"],
        AssignedToLookupId="7",
    ),
    list_item(2, "Libre", "À faire"),
    list_item(3, "Ailleurs", "À faire", AssignedToLookupId="8"),
    list_item(4, "Fini", "Terminé", AssignedToLookupId="7"),
]


async def test_sharepoint_list_items_with_person_column_and_paging():
    site = SharePoint(ITEMS)
    adapter = sharepoint(site)
    issues = {issue.title: issue for issue in await adapter.fetch_issues_by_states(["À faire"])}
    assert set(issues) == {"Mine", "Libre", "Ailleurs"}
    mine = issues["Mine"]
    assert mine.id == f"spl:{adapter.instance}:1" and mine.dispatchable and mine.assignee_id == "u1"
    assert mine.description == "Faire & vérifier" and mine.labels == ["agent"]
    assert issues["Libre"].unassigned and not issues["Libre"].dispatchable
    assert not issues["Ailleurs"].dispatchable and not issues["Ailleurs"].unassigned
    assert (await adapter.boards())[0]["name"] == "Tickets équipe"
    assert await adapter.fetch_issues_by_ids([mine.id, f"spl:{adapter.instance}:404"]) == [mine]
    await adapter.close()


async def test_sharepoint_assign_create_and_remove_labels():
    site = SharePoint(ITEMS)
    adapter = sharepoint(site, active_labels=["agent"])
    free = (await adapter.fetch_issues_by_ids([f"spl:{adapter.instance}:2"]))[0]
    assigned = await adapter.assign_to_me(free)
    assert assigned.assignee_id == "u1" and site.writes[-1] == {"AssignedToLookupId": "7"}

    created = await adapter.create_issue("Nouveau", "Texte", ["ui"])
    assert created.dispatchable and created.labels == ["agent", "ui"]
    assert site.writes[-1] == {
        "Title": "Nouveau",
        "Details": "Texte",
        "Statut": "À faire",
        "Etiquettes@odata.type": "Collection(Edm.String)",
        "Etiquettes": ["ui", "agent"],
        "AssignedToLookupId": "7",
    }

    await adapter.remove_labels(created, ["agent"])
    assert site.writes[-1] == {"Etiquettes@odata.type": "Collection(Edm.String)", "Etiquettes": ["ui"]}
    await adapter.close()


async def test_sharepoint_unknown_list_or_column():
    adapter = sharepoint(
        SharePoint(ITEMS), list="Inconnue", site="https://contoso.sharepoint.com/sites/Equipe"
    )
    with pytest.raises(FactoryError) as error:
        await adapter.fetch_issues_by_states(["À faire"])
    assert "Inconnue" in error.value.message
    adapter = sharepoint(SharePoint(ITEMS), assignee_column="Propriétaire")
    with pytest.raises(FactoryError) as error:
        await adapter.fetch_issues_by_states(["À faire"])
    assert "Propriétaire" in error.value.message
    await adapter.close()


# Sign-in and configuration


async def test_device_code_flow_statuses():
    answers = iter(
        [
            {"error": "authorization_pending"},
            {"error": "slow_down"},
            {"refresh_token": "rt", "access_token": "at"},
        ]
    )

    def handler(request):
        form = parse_qs(request.content.decode())
        if request.url.path.endswith("/devicecode"):
            assert form["scope"] == ["offline_access User.Read Sites.ReadWrite.All"]
            return response(
                request,
                {
                    "device_code": "dc",
                    "user_code": "ABCD",
                    "expires_in": 900,
                    "interval": 5,
                    "verification_uri": "https://microsoft.com/devicelogin",
                },
            )
        assert form["device_code"] == ["dc"]
        payload = next(answers)
        return response(request, payload, 400 if "error" in payload else 200)

    transport = httpx.MockTransport(handler)
    started = await start_device_login("contoso.com", CLIENT, transport=transport)
    assert started["user_code"] == "ABCD" and started["device_code"] == "dc"
    statuses = [await poll_device_login("contoso.com", CLIENT, "dc", transport=transport) for _ in range(3)]
    assert statuses == [
        {"status": "pending"},
        {"status": "slow_down"},
        {"status": "done", "refresh_token": "rt"},
    ]

    def public_client_disabled(request):
        return response(request, {"error": "invalid_client"}, 401)

    with pytest.raises(FactoryError) as error:
        await start_device_login("contoso.com", CLIENT, transport=httpx.MockTransport(public_client_disabled))
    assert "public client" in error.value.message
    with pytest.raises(FactoryError):
        await start_device_login("contoso.com", "not-a-guid")


def test_site_addresses():
    assert site_path("https://contoso.sharepoint.com/sites/Equipe/Lists/Backlog/AllItems.aspx") == (
        "/sites/contoso.sharepoint.com:/sites/Equipe:"
    )
    assert site_path("https://contoso.sharepoint.com/") == "/sites/contoso.sharepoint.com"
    assert site_path("https://contoso.sharepoint.com/sites/Mon%20%C3%89quipe") == (
        "/sites/contoso.sharepoint.com:/sites/Mon%20%C3%89quipe:"
    )
    with pytest.raises(FactoryError):
        site_path("http://contoso.sharepoint.com/sites/Equipe")


def test_source_form_builds_microsoft_trackers():
    draft = SourceDraft(
        id="backlog",
        kind="m365_excel",
        repository="/tmp/repo",
        token_name="m365-backlog",
        provider={
            "client_id": CLIENT,
            "file": "Backlog/tickets.xlsx",
            "table": "Tickets",
            "url": "https://evil",
        },
        active_states=["À faire"],
        terminal_states=["Terminé"],
        active_filter=["agent"],
    )
    tracker = draft.tracker()
    assert tracker.provider == {
        "client_id": CLIENT,
        "file": "Backlog/tickets.xlsx",
        "table": "Tickets",
        "token_ref": "keyring:m365-backlog",
        "active_labels": ["agent"],
    }
    adapter = build_tracker(tracker, VaultSecrets())
    assert isinstance(adapter, ExcelAdapter) and adapter.url == "https://graph.microsoft.com/v1.0"
    with pytest.raises(FactoryError):
        SourceDraft(**{**draft.model_dump(), "kind": "m365_list"}).tracker()


def test_sign_in_routes_keep_the_device_code_and_save_the_refresh_token(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from dark_factory import microsoft
    from dark_factory.api import create_app

    polls = iter([{"status": "pending"}, {"status": "done", "refresh_token": "rt-secret"}])

    async def start(tenant, client_id):
        return {
            "device_code": "dc-secret",
            "user_code": "ABCD",
            "verification_uri": "https://microsoft.com/devicelogin",
            "expires_in": 900,
            "interval": 5,
        }

    async def poll(tenant, client_id, device_code):
        assert (tenant, client_id, device_code) == ("contoso.com", CLIENT, "dc-secret")
        return next(polls)

    monkeypatch.setattr(microsoft, "start_device_login", start)
    monkeypatch.setattr(microsoft, "poll_device_login", poll)
    headers = {"Authorization": "Bearer t"}
    with TestClient(create_app(tmp_path, token="t"), headers=headers) as client:
        saved = {}
        client.app.state.orchestrator.secrets.save = lambda name, value: saved.update({name: value})
        started = client.post(
            "/api/v1/microsoft/login",
            json={"tenant": "contoso.com", "client_id": CLIENT, "token_name": "m365-x"},
        ).json()
        assert started["user_code"] == "ABCD" and "device_code" not in started
        route = f"/api/v1/microsoft/login/{started['login_id']}"
        assert client.post(route).json() == {"status": "pending"}
        assert client.post(route).json() == {"status": "done"} and saved == {"m365-x": "rt-secret"}
        assert client.post(route).json() == {"status": "expired"}  # A finished sign-in is forgotten.
        assert (
            client.post(
                "/api/v1/microsoft/login", json={"client_id": CLIENT, "token_name": "a b"}
            ).status_code
            == 422
        )


def test_source_summary_names_the_file_or_the_list():
    from types import SimpleNamespace

    from dark_factory.orchestrator import source_summary

    def summary(tracker):
        return source_summary(SimpleNamespace(config=SimpleNamespace(tracker=tracker)))

    excel = summary(config("m365_excel", file="Backlog/tickets.xlsx", table="Tickets"))
    assert excel == {
        "kind": "m365_excel",
        "remote": "Backlog/tickets.xlsx · Tickets",
        "secret": "keyring:m365-test",
    }
    assert summary(config("m365_list", list="Backlog"))["remote"] == "Backlog"
