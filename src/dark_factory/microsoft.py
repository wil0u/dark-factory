"""Microsoft 365 sources, through Microsoft Graph: rows of an Excel table, items of a SharePoint list.

Sign-in uses the user's own account (OAuth 2.0 device code flow, public client app registered
in Entra ID). The vault holds only the refresh token, under the source's secret name; the adapter
exchanges it for short-lived access tokens and saves the rotated refresh token back when it can.

Columns are named by their display name, as the user sees them in Excel or SharePoint.
"""

from __future__ import annotations

import base64
import html
import logging
import re
import time
from urllib.parse import quote, unquote, urlsplit

import httpx

from .config import normalize
from .domain import FactoryError, Issue, digest
from .trackers import HTTPTracker, issue_labels, optional_time

log = logging.getLogger(__name__)

GRAPH = "https://graph.microsoft.com/v1.0"
LOGIN = "https://login.microsoftonline.com"
# Delegated permissions: read and write list items and files of the sites the user can open.
SCOPES = "offline_access User.Read Sites.ReadWrite.All"
TENANT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,99}$")
CLIENT_ID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
SIGN_IN_AGAIN = "Microsoft 365 sign-in expired or was revoked: sign in again from the source form"


def check_app(tenant: str, client_id: str) -> tuple[str, str]:
    tenant, client_id = (tenant or "organizations").strip(), (client_id or "").strip()
    if not TENANT.fullmatch(tenant):
        raise FactoryError("tracker_config_error", "Tenant must be a tenant ID, a domain or organizations")
    if not CLIENT_ID.fullmatch(client_id):
        raise FactoryError("tracker_config_error", "Client ID must be the application (client) ID, a GUID")
    return tenant, client_id


def token_error(payload: dict) -> FactoryError:
    error = payload.get("error")
    if error in {"invalid_grant", "interaction_required", "consent_required"}:
        return FactoryError("tracker_auth_error", SIGN_IN_AGAIN)
    if error in {"invalid_client", "unauthorized_client"}:
        return FactoryError(
            "tracker_auth_error",
            "The Entra ID application refuses this sign-in: enable « Allow public client flows »",
        )
    return FactoryError("tracker_auth_error", f"Microsoft sign-in failed ({error or 'unknown error'})")


async def post_form(client: httpx.AsyncClient, url: str, data: dict) -> tuple[int, dict]:
    try:
        response = await client.post(url, data=data)
    except httpx.HTTPError as exc:
        raise FactoryError(
            "tracker_transport_error", "Microsoft sign-in is unreachable", retryable=True
        ) from exc
    try:
        payload = response.json()
    except ValueError as exc:
        raise FactoryError("tracker_payload_error", "Microsoft sign-in returned invalid JSON") from exc
    return response.status_code, payload if isinstance(payload, dict) else {}


async def start_device_login(tenant, client_id, *, transport=None) -> dict:
    """First step of the device code flow: the code the user types at the verification URL."""
    tenant, client_id = check_app(tenant, client_id)
    async with httpx.AsyncClient(timeout=30, transport=transport) as client:
        status, payload = await post_form(
            client,
            f"{LOGIN}/{quote(tenant)}/oauth2/v2.0/devicecode",
            {"client_id": client_id, "scope": SCOPES},
        )
    if status >= 400 or not payload.get("device_code"):
        raise token_error(payload)
    return {
        "device_code": payload["device_code"],
        "user_code": payload["user_code"],
        "verification_uri": payload.get("verification_uri") or "https://microsoft.com/devicelogin",
        "expires_in": int(payload.get("expires_in") or 900),
        "interval": max(int(payload.get("interval") or 5), 1),
    }


async def poll_device_login(tenant, client_id, device_code, *, transport=None) -> dict:
    """One poll: {status: pending | slow_down | done | expired | denied}, refresh token when done."""
    tenant, client_id = check_app(tenant, client_id)
    async with httpx.AsyncClient(timeout=30, transport=transport) as client:
        status, payload = await post_form(
            client,
            f"{LOGIN}/{quote(tenant)}/oauth2/v2.0/token",
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "client_id": client_id,
                "device_code": device_code,
            },
        )
    if status < 400 and payload.get("refresh_token"):
        return {"status": "done", "refresh_token": payload["refresh_token"]}
    error = payload.get("error")
    if error == "authorization_pending":
        return {"status": "pending"}
    if error == "slow_down":
        return {"status": "slow_down"}
    if error in {"expired_token", "code_expired"}:
        return {"status": "expired"}
    if error in {"authorization_declined", "access_denied"}:
        return {"status": "denied"}
    raise token_error(payload)


def site_path(url: str) -> str:
    """Graph path of a SharePoint site from its address: /sites/host:/sites/team, or /sites/host."""
    parts = urlsplit(url.strip())
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise FactoryError("tracker_config_error", "The SharePoint site must be an https:// address")
    path = unquote(parts.path).rstrip("/")
    for marker in ("/Lists/", "/Shared Documents", "/Documents partages", "/_layouts/", "/SitePages/"):
        if marker.lower() in (path + "/").lower():
            path = path[: (path + "/").lower().index(marker.lower())]
    return f"/sites/{parts.hostname}" + (f":{quote(path)}:" if path else "")


def share_id(url: str) -> str:
    """Graph identifier of any SharePoint or OneDrive link: u! followed by base64url, unpadded."""
    return "u!" + base64.urlsafe_b64encode(url.strip().encode()).decode().rstrip("=")


def cell_text(value) -> str:
    """Excel numbers come back as floats: the ID 12 is read 12.0."""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return "" if value is None else str(value).strip()


def plain_text(value) -> str | None:
    """Rich text columns arrive as HTML: keep their text only."""
    text = cell_text(value)
    if "<" in text and ">" in text:
        text = re.sub(r"<br\s*/?>|</p>|</div>|</li>", "\n", text, flags=re.I)
        text = html.unescape(re.sub(r"<[^>]+>", "", text))
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text or None


def split_labels(value) -> list[str]:
    values = value if isinstance(value, list) else re.split(r"[,;]", cell_text(value))
    return [cell_text(label) for label in values if cell_text(label)]


def table_header(names, columns: dict, required) -> tuple[list[str], dict[str, int]]:
    """Header of an Excel table, and each column's position by lowercase name.

    A column the ticket needs (`required(role)`) and absent from the header is a configuration error.
    """
    header = [cell_text(name) for name in names]
    index = {}
    for position, name in enumerate(header):
        index.setdefault(name.lower(), position)
    for role, name in columns.items():
        if name and name.lower() not in index and required(role):
            raise FactoryError("tracker_config_error", f"Column {name!r} is missing from the Excel table")
    return header, index


def table_records(index: dict[str, int], rows, columns: dict) -> list[dict]:
    """Rows as {column role: value, row: position}, skipping blank IDs and duplicated IDs.

    Excel rows have no identity of their own: the ID column, filled by the team, names each ticket.
    """

    def cell(row, role):
        name = columns[role]
        position = index.get(name.lower()) if name else None
        return row[position] if position is not None and position < len(row) else None

    records, seen, duplicated = [], set(), set()
    for position, row in enumerate(rows):
        native = cell_text(cell(row, "id"))
        if not native:
            continue
        if native in seen:
            duplicated.add(native)
        seen.add(native)
        records.append({"row": position, **{role: cell(row, role) for role in columns}, "id": native})
    if duplicated:
        log.warning("Excel IDs used by several rows are ignored")
    return [record for record in records if record["id"] not in duplicated]


class GraphTracker(HTTPTracker):
    """Shared by the Excel and SharePoint list sources: sign-in, paging and column mapping."""

    WRITE_DENIED = "The Microsoft 365 account cannot write here: it needs edit access to the file or list"
    PREFIX = ""

    def __init__(self, config, secrets, transport=None):
        provider = {"url": GRAPH, **config.provider}
        provider["url"] = GRAPH  # Never another host: the token is a Microsoft one.
        self.secrets = secrets
        super().__init__(config.model_copy(update={"provider": provider}), secrets, transport)
        self.tenant, self.client_id = check_app(
            str(self.provider.get("tenant") or "organizations"), str(self.provider.get("client_id") or "")
        )
        self.columns = {
            role: str(self.provider.get(f"{role}_column") or default).strip()
            for role, default in (
                ("title", "Title"),
                ("description", "Description"),
                ("state", "Status"),
                ("labels", ""),
                ("assignee", ""),
            )
        }
        self.instance = digest([self.PREFIX, *self.location()])[:12]
        self._access, self._expires = None, 0.0

    def location(self) -> list[str]:
        raise NotImplementedError

    def required(self, role) -> bool:
        """A missing column fails the source when the ticket needs it or the user named it."""
        return role in {"id", "title", "state"} or bool(self.provider.get(f"{role}_column"))

    def configure_auth(self, token):
        self._refresh = token

    async def access_token(self, *, renew=False):
        if self._access and not renew and time.monotonic() < self._expires:
            return self._access
        self.client.headers.pop("Authorization", None)
        status, payload = await post_form(
            self.client,
            f"{LOGIN}/{quote(self.tenant)}/oauth2/v2.0/token",
            {
                "grant_type": "refresh_token",
                "client_id": self.client_id,
                "refresh_token": self._refresh,
                "scope": SCOPES,
            },
        )
        if status >= 400 or not payload.get("access_token"):
            raise token_error(payload)
        self._access = payload["access_token"]
        self._expires = time.monotonic() + max(int(payload.get("expires_in") or 3600) - 300, 60)
        rotated = payload.get("refresh_token")
        if rotated and rotated != self._refresh:
            self._refresh = rotated
            self.save_refresh_token(rotated)
        return self._access

    def save_refresh_token(self, value):
        reference = str(self.provider.get("token_ref", ""))
        # A form check (DraftSecrets) cannot save: the previous refresh token stays valid.
        if reference.startswith("keyring:") and hasattr(self.secrets, "save"):
            try:
                self.secrets.save(reference.removeprefix("keyring:"), value)
            except Exception:
                log.warning("Could not save the rotated Microsoft 365 refresh token")

    async def request(self, method, path, **kwargs):
        self.client.headers["Authorization"] = f"Bearer {await self.access_token()}"
        try:
            return await super().request(method, path, **kwargs)
        except FactoryError as exc:
            if getattr(exc, "status", None) != 401:
                raise
        # An access token revoked before its expiry: one new attempt with a fresh one.
        self.client.headers["Authorization"] = f"Bearer {await self.access_token(renew=True)}"
        return await super().request(method, path, **kwargs)

    async def current_user(self):
        if self._user is None:
            self._user, _ = await self.request(
                "GET", "/me", params={"$select": "id,displayName,mail,userPrincipalName"}
            )
        return {"id": str(self._user["id"]), "name": self._user.get("displayName") or self._user.get("mail")}

    def my_names(self) -> set[str]:
        return {
            str(self._user.get(key)).strip().lower()
            for key in ("displayName", "mail", "userPrincipalName")
            if self._user.get(key)
        }

    async def pages(self, path, params=None, **kwargs):
        result, url = [], path
        for _ in range(1000):
            data, _ = await self.request("GET", url, params=params, **kwargs)
            if not isinstance(data, dict) or not isinstance(data.get("value"), list):
                raise FactoryError("tracker_payload_error", "Expected a paginated list")
            result.extend(data["value"])
            following = data.get("@odata.nextLink")
            if not following:
                return result
            if not following.startswith(self.url + "/"):
                raise FactoryError("tracker_pagination_error", "Invalid provider pagination")
            url, params = following.removeprefix(self.url), None
        raise FactoryError("tracker_pagination_error", "Source exceeds safety pagination limit")

    def ownership(self, assignee) -> tuple[bool, bool]:
        """(mine, unassigned). Without an assignee column, every row is the user's."""
        if not self.columns["assignee"]:
            return True, False
        names = {name.lower() for name in split_labels(assignee)}
        return bool(names & self.my_names()), not names

    def build_issue(self, *, native, title, state, description, labels, assignee, **extra):
        mine, unassigned = self.ownership(assignee)
        wanted = normalize(self.provider.get("active_labels", []))
        return Issue(
            id=f"{self.PREFIX.lower()}:{self.instance}:{native}",
            identifier=f"{self.PREFIX}-{self.instance}-{native}",
            title=title,
            state=state,
            description=description,
            dispatchable=mine and (not wanted or bool(wanted & normalize(labels))),
            assignee_id=str(self._user["id"]) if mine and self.columns["assignee"] else None,
            unassigned=unassigned,
            labels=labels,
            **extra,
        )

    def native_ids(self, ids) -> list[str]:
        result = []
        for identifier in set(ids):
            prefix, _, rest = identifier.partition(":")
            instance, _, native = rest.partition(":")
            if prefix != self.PREFIX.lower() or instance != self.instance or not native:
                raise FactoryError("invalid_issue_id", "Issue belongs to another provider instance")
            result.append(native)
        return result


class ExcelAdapter(GraphTracker):
    """Rows of a table of an Excel workbook in SharePoint or OneDrive. One row, one ticket.

    Rows have no stable identity in Excel: an ID column, filled by the team, names each ticket.
    """

    PREFIX = "XL"

    def __init__(self, config, secrets, transport=None):
        super().__init__(config, secrets, transport)
        self.require("file", "table")
        self.columns["id"] = str(self.provider.get("id_column") or "ID").strip()

    def location(self):
        return [str(self.provider.get(key) or "").strip() for key in ("site", "file", "table")]

    async def scope(self):
        if self._scope is None:
            file, site = str(self.provider["file"]).strip(), str(self.provider.get("site") or "").strip()
            if file.startswith("https://"):
                item, _ = await self.request("GET", f"/shares/{share_id(file)}/driveItem")
            else:
                drive = f"{site_path(site)}/drive" if site else "/me/drive"
                item, _ = await self.request("GET", f"{drive}/root:/{quote(file.strip('/'))}")
            drive_id = (item.get("parentReference") or {}).get("driveId")
            if not drive_id or not item.get("id"):
                raise FactoryError("tracker_config_error", "The Excel file was not found")
            table = quote(str(self.provider["table"]).strip(), safe="")
            self._scope = {
                "root": f"/drives/{drive_id}/items/{item['id']}/workbook/tables/{table}",
                "name": item.get("name") or file,
                "url": item.get("webUrl"),
            }
        await self.current_user()
        return self._scope

    def refresh_scope(self):
        pass  # The file and its table do not move between polls; the rows are read every time.

    async def boards(self):
        scope = await self.scope()
        return [{"id": scope["root"], "name": f"{scope['name']} · {self.provider['table']}"}]

    async def sheet(self):
        """Header and rows of the table, read in one request."""
        scope = await self.scope()
        data, _ = await self.request("GET", scope["root"] + "/range", params={"$select": "values"})
        values = (data or {}).get("values")
        if not isinstance(values, list) or not values:
            raise FactoryError("tracker_payload_error", "The Excel table returned no header")
        header, index = table_header(values[0], self.columns, self.required)
        return header, index, values[1:]

    def records(self, index, rows):
        return table_records(index, rows, self.columns)

    def to_issue(self, record):
        scope = self._scope
        return self.build_issue(
            native=record["id"],
            title=cell_text(record["title"]),
            state=cell_text(record["state"]),
            description=plain_text(record["description"]),
            labels=split_labels(record["labels"]),
            assignee=record["assignee"],
            url=scope.get("url"),
            board_url=scope.get("url"),
            native_ref={"id": record["id"], "row": record["row"]},
        )

    async def fetch_issues_by_states(self, states):
        if not states:
            return []
        _, index, rows = await self.sheet()
        wanted = normalize(states)
        issues = self.normalize_records(self.records(index, rows))
        return [issue for issue in issues if issue.state.lower() in wanted]

    async def fetch_issues_by_ids(self, ids):
        if not ids:
            return []
        await self.scope()
        natives = set(self.native_ids(ids))
        _, index, rows = await self.sheet()
        records = [record for record in self.records(index, rows) if record["id"] in natives]
        return self.normalize_records(records, strict=True)

    async def update_row(self, issue, changes: dict):
        """Rewrites some cells of a ticket's row, found again by its ID: rows may have moved."""
        header, index, rows = await self.sheet()
        record = next((r for r in self.records(index, rows) if r["id"] == issue.native_ref["id"]), None)
        if record is None:
            raise FactoryError("assignment_failed", "The row of this ticket is no longer in the table")
        # null leaves a cell as it is: only the changed cells are written, formulas are kept.
        row = [None] * len(header)
        for role, value in changes.items():
            row[index[self.columns[role].lower()]] = value
        await self.write(
            "PATCH",
            f"{self._scope['root']}/rows/itemAt(index={record['row']})",
            json={"values": [row]},
            refused=("assignment_failed", "Excel refused the change"),
        )
        updated = await self.fetch_issues_by_ids([issue.id])
        if not updated:
            raise FactoryError("assignment_failed", "Excel did not confirm the change")
        return updated[0]

    async def assign_to_me(self, issue):
        if not self.columns["assignee"]:
            raise FactoryError("issue_ineligible", "This source has no assignee column")
        await self.current_user()
        me = self._user.get("mail") or self._user.get("userPrincipalName") or self._user["displayName"]
        updated = await self.update_row(issue, {"assignee": me})
        if updated.assignee_id != str(self._user["id"]):
            raise FactoryError("assignment_failed", "Excel did not confirm the assignment")
        return updated

    async def remove_labels(self, issue, labels):
        if not self.columns["labels"]:
            return
        removed = normalize(labels)
        current = await self.fetch_issues_by_ids([issue.id])
        if current:
            kept = [label for label in current[0].labels if label.lower() not in removed]
            await self.update_row(issue, {"labels": ", ".join(kept)})

    async def create_issue(self, title, description, labels):
        """Appends a row: next numeric ID, first active state, assigned to the user when possible."""
        header, index, rows = await self.sheet()
        await self.current_user()
        numbers = [int(r["id"]) for r in self.records(index, rows) if r["id"].isdigit()]
        native = str(max(numbers, default=0) + 1)
        cells = {
            "id": int(native),
            "title": title,
            "description": description or "",
            "state": self.config.active_states[0],
            "labels": ", ".join(issue_labels(labels, self.provider.get("active_labels", []))),
            "assignee": self._user.get("mail") or self._user.get("userPrincipalName") or "",
        }
        row = [None] * len(header)
        for role, value in cells.items():
            name = self.columns[role]
            if name and name.lower() in index:
                row[index[name.lower()]] = value
        await self.write("POST", f"{self._scope['root']}/rows", json={"values": [row]})
        created = await self.fetch_issues_by_ids([f"xl:{self.instance}:{native}"])
        if not created:
            raise FactoryError("issue_create_error", "Excel did not confirm the new row")
        return created[0]


class SharePointListAdapter(GraphTracker):
    """Items of a SharePoint list. The item ID is the ticket's stable identity."""

    PREFIX = "SPL"

    def __init__(self, config, secrets, transport=None):
        super().__init__(config, secrets, transport)
        self.require("list")
        list_ref = str(self.provider["list"]).strip()
        if list_ref.startswith("https://"):
            path = unquote(urlsplit(list_ref).path)
            match = re.search(r"/Lists/([^/]+)", path, flags=re.I)
            if not match:
                raise FactoryError("tracker_config_error", "This address is not the one of a SharePoint list")
            self.site, self.list_name = list_ref, match.group(1)
        else:
            self.require("site")
            self.site, self.list_name = str(self.provider["site"]).strip(), list_ref
        self.site_path = site_path(self.site)

    def location(self):
        return [str(self.provider.get(key) or "").strip() for key in ("site", "list")]

    async def scope(self):
        if self._scope is None:
            site, _ = await self.request("GET", self.site_path, params={"$select": "id,webUrl"})
            lists = await self.pages(f"/sites/{site['id']}/lists", {"$select": "id,name,displayName,webUrl"})
            wanted = self.list_name.lower()
            found = next(
                (
                    x
                    for x in lists
                    if wanted in {str(x.get("displayName", "")).lower(), str(x.get("name", "")).lower()}
                ),
                None,
            )
            if not found:
                raise FactoryError(
                    "tracker_config_error", f"List {self.list_name!r} was not found on this site"
                )
            root = f"/sites/{site['id']}/lists/{found['id']}"
            columns = await self.pages(
                f"{root}/columns", {"$select": "name,displayName,personOrGroup,choice"}
            )
            self._scope = {
                "root": root,
                "name": found.get("displayName"),
                "url": found.get("webUrl"),
                "fields": self.field_names(columns),
            }
        await self.current_user()
        return self._scope

    def field_names(self, columns):
        """Internal name of each role's column: Graph reads and writes fields by internal name."""
        by_name = {}
        for column in columns:
            for key in ("displayName", "name"):
                if column.get(key):
                    by_name.setdefault(str(column[key]).lower(), column)
        fields = {}
        for role, name in self.columns.items():
            if not name:
                continue
            column = by_name.get(name.lower())
            if column is None:
                if self.required(role):
                    raise FactoryError("tracker_config_error", f"Column {name!r} is missing from the list")
                continue
            fields[role] = {
                "name": column["name"],
                "person": "personOrGroup" in column,
                "multi": bool((column.get("choice") or {}).get("allowMultipleValues")),
            }
        return fields

    async def boards(self):
        scope = await self.scope()
        return [{"id": scope["root"], "name": scope["name"]}]

    def field(self, item, role):
        spec = self._scope["fields"].get(role)
        if not spec:
            return None
        fields = item.get("fields") or {}
        if spec["person"]:
            # Person columns carry the site user ID; the display name is resolved by lookup.
            return fields.get(spec["name"] + "LookupId") or None
        return fields.get(spec["name"])

    def ownership(self, assignee):
        spec = self._scope["fields"].get("assignee")
        if spec and spec["person"]:
            if assignee in (None, "", []):
                return False, True
            ids = {str(x) for x in (assignee if isinstance(assignee, list) else [assignee])}
            return bool(self._scope.get("lookup_id") in ids), False
        return super().ownership(assignee)

    async def lookup_id(self):
        """The user's ID in this site's user list, to recognize them in a person column."""
        spec = self._scope["fields"].get("assignee")
        if not spec or not spec["person"] or "lookup_id" in self._scope:
            return
        site_id = self._scope["root"].split("/lists/")[0]
        email = self._user.get("mail") or self._user.get("userPrincipalName") or ""
        try:
            items = await self.pages(
                f"{site_id}/lists/User Information List/items",
                {"$filter": f"fields/EMail eq '{email.replace(chr(39), chr(39) * 2)}'", "$select": "id"},
                # The user list has no index on EMail: SharePoint refuses the filter without this.
                headers={"Prefer": "HonorNonIndexedQueriesWarningMayFailRandomly"},
            )
        except FactoryError as exc:
            if exc.code not in {"tracker_http_error", "tracker_auth_error"}:
                raise
            log.warning("Could not find the user in the SharePoint user list")
            items = []
        # None: nobody is recognized in the person column, every ticket stays out of reach.
        self._scope["lookup_id"] = str(items[0]["id"]) if items else None

    def to_issue(self, item):
        return self.build_issue(
            native=str(item["id"]),
            title=cell_text(self.field(item, "title")),
            state=cell_text(self.field(item, "state")),
            description=plain_text(self.field(item, "description")),
            labels=split_labels(self.field(item, "labels")),
            assignee=self.field(item, "assignee"),
            url=item.get("webUrl"),
            board_url=self._scope.get("url"),
            native_ref={"id": str(item["id"])},
            created_at=optional_time(item.get("createdDateTime")),
            updated_at=optional_time(item.get("lastModifiedDateTime")),
        )

    async def items(self, params=None):
        scope = await self.scope()
        await self.lookup_id()
        return await self.pages(f"{scope['root']}/items", {"$expand": "fields", **(params or {})})

    async def fetch_issues_by_states(self, states):
        if not states:
            return []
        wanted = normalize(states)
        # Filtering on a column needs an index in SharePoint: the states are filtered here.
        issues = self.normalize_records(await self.items())
        return [issue for issue in issues if issue.state.lower() in wanted]

    async def fetch_issues_by_ids(self, ids):
        if not ids:
            return []
        scope = await self.scope()
        await self.lookup_id()
        records = []
        for native in sorted(self.native_ids(ids)):
            if not native.isdigit():
                continue
            item, _ = await self.request(
                "GET", f"{scope['root']}/items/{native}", params={"$expand": "fields"}, missing=(404,)
            )
            if item is not None:
                records.append(item)
        return self.normalize_records(records, strict=True)

    def field_values(self, values: dict) -> dict:
        result = {}
        for role, value in values.items():
            spec = self._scope["fields"].get(role)
            if not spec:
                continue
            if spec["multi"]:
                result[spec["name"] + "@odata.type"] = "Collection(Edm.String)"
                result[spec["name"]] = value if isinstance(value, list) else split_labels(value)
            elif isinstance(value, list):
                result[spec["name"]] = ", ".join(value)
            else:
                result[spec["name"]] = value
        return result

    async def assign_to_me(self, issue):
        await self.scope()
        spec = self._scope["fields"].get("assignee")
        if not spec:
            raise FactoryError("issue_ineligible", "This source has no assignee column")
        await self.lookup_id()
        if spec["person"]:
            if not self._scope.get("lookup_id"):
                raise FactoryError("assignment_failed", "Your account is unknown to this SharePoint site")
            fields = {spec["name"] + "LookupId": self._scope["lookup_id"]}
        else:
            fields = {spec["name"]: self._user.get("mail") or self._user.get("userPrincipalName")}
        await self.write(
            "PATCH",
            f"{self._scope['root']}/items/{issue.native_ref['id']}/fields",
            json=fields,
            refused=("assignment_failed", "SharePoint refused the assignment"),
        )
        updated = await self.fetch_issues_by_ids([issue.id])
        if not updated or updated[0].assignee_id != str(self._user["id"]):
            raise FactoryError("assignment_failed", "SharePoint did not confirm the assignment")
        return updated[0]

    async def remove_labels(self, issue, labels):
        await self.scope()
        if "labels" not in self._scope["fields"]:
            return
        removed = normalize(labels)
        current = await self.fetch_issues_by_ids([issue.id])
        if current:
            kept = [label for label in current[0].labels if label.lower() not in removed]
            await self.write(
                "PATCH",
                f"{self._scope['root']}/items/{issue.native_ref['id']}/fields",
                json=self.field_values({"labels": kept}),
            )

    async def create_issue(self, title, description, labels):
        scope = await self.scope()
        await self.lookup_id()
        values = {
            "title": title,
            "description": description or "",
            "state": self.config.active_states[0],
            "labels": issue_labels(labels, self.provider.get("active_labels", [])),
        }
        fields = self.field_values(values)
        assignee = scope["fields"].get("assignee")
        if assignee and assignee["person"] and scope.get("lookup_id"):
            fields[assignee["name"] + "LookupId"] = scope["lookup_id"]
        elif assignee and not assignee["person"]:
            fields[assignee["name"]] = self._user.get("mail") or self._user.get("userPrincipalName")
        created, _ = await self.write("POST", f"{scope['root']}/items", json={"fields": fields})
        issue = await self.fetch_issues_by_ids([f"spl:{self.instance}:{created['id']}"])
        if not issue:
            raise FactoryError("issue_create_error", "SharePoint did not confirm the new item")
        return issue[0]
