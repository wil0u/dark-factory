from __future__ import annotations

import logging
from datetime import datetime
from urllib.parse import quote, urlsplit

import httpx
from pydantic import ValidationError

from .config import TrackerConfig, normalize
from .domain import FactoryError, Issue, digest
from .secrets import Secrets

log = logging.getLogger(__name__)


def optional_time(value):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None
    except (ValueError, TypeError, AttributeError):
        return None


def optional_priority(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class HTTPTracker:
    def __init__(self, config: TrackerConfig, secrets: Secrets, transport=None):
        self.config, self.provider = config, config.provider
        endpoint = self.provider.get("url", "")
        parts = urlsplit(endpoint)
        if (
            not parts.hostname
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
            or parts.scheme not in {"https", "http"}
            or (parts.scheme == "http" and not self.provider.get("allow_http", False))
        ):
            raise FactoryError("tracker_config_error", "A credential-free HTTPS provider URL is required")
        self.url = endpoint.rstrip("/")
        self.instance = digest(self.url.lower())[:12]
        token = secrets.resolve(self.provider.get("token_ref", ""))
        self.client = httpx.AsyncClient(timeout=30, follow_redirects=False, transport=transport)
        self.configure_auth(token)
        self._user = None
        self._scope = None

    def configure_auth(self, token: str):
        raise NotImplementedError

    def require(self, *names):
        for name in names:
            if not self.provider.get(name):
                raise FactoryError("tracker_config_error", f"Missing provider configuration: {name}")

    async def request(self, method, path, *, missing=(), **kwargs):
        try:
            response = await self.client.request(method, self.url + path, **kwargs)
        except httpx.HTTPError as exc:
            raise FactoryError(
                "tracker_transport_error", "Provider connection failed", retryable=True
            ) from exc
        if response.status_code in missing:
            return None, response.headers
        # GitHub signals an exhausted quota with 403 and x-ratelimit-remaining: 0.
        if response.status_code == 429 or (
            response.status_code == 403 and response.headers.get("x-ratelimit-remaining") == "0"
        ):
            try:
                if "Retry-After" in response.headers:
                    delay = float(response.headers["Retry-After"])
                elif "x-ratelimit-reset" in response.headers:
                    delay = float(response.headers["x-ratelimit-reset"]) - datetime.now().timestamp()
                else:
                    delay = 30
                delay = min(max(delay, 1), 3600)
            except ValueError:
                delay = 30
            raise FactoryError(
                "tracker_rate_limited", "Provider rate limit reached", retryable=True, retry_after=delay
            )
        if response.status_code >= 400 or response.is_redirect:
            raise FactoryError(
                "tracker_auth_error" if response.status_code in {401, 403} else "tracker_http_error",
                f"Provider returned HTTP {response.status_code}",
                retryable=response.status_code >= 500,
            )
        try:
            return response.json(), response.headers
        except ValueError as exc:
            raise FactoryError("tracker_payload_error", "Provider returned invalid JSON") from exc

    async def close(self):
        await self.client.aclose()

    def refresh_scope(self):
        self._scope = None

    async def current_user(self):
        raise NotImplementedError

    def normalize_records(self, records, *, strict=False):
        result = []
        for record in records:
            try:
                issue = self.to_issue(record)
                if issue is not None:
                    result.append(issue)
            except (ValueError, TypeError, KeyError, ValidationError, AttributeError) as exc:
                if strict:
                    raise FactoryError("tracker_payload_error", "Requested issue is malformed") from exc
                log.warning("Omitted malformed provider issue")
        return result


class GitLabAdapter(HTTPTracker):
    def __init__(self, config, secrets, transport=None):
        super().__init__(config, secrets, transport)
        self.require("project", "board_id")
        self.project_path = quote(str(self.provider["project"]), safe="")
        self.root = f"/api/v4/projects/{self.project_path}"

    def configure_auth(self, token):
        self.client.headers["PRIVATE-TOKEN"] = token

    async def current_user(self):
        if self._user is None:
            self._user, _ = await self.request("GET", "/api/v4/user")
        return {"id": str(self._user["id"]), "name": self._user.get("name", self._user.get("username"))}

    async def pages(self, path, params=None):
        result, page = [], 1
        while True:
            data, headers = await self.request(
                "GET", path, params={**(params or {}), "per_page": 100, "page": page}
            )
            if not isinstance(data, list):
                raise FactoryError("tracker_payload_error", "Expected a paginated list")
            result.extend(data)
            next_page = headers.get("x-next-page")
            if not next_page and len(data) < 100:
                return result
            following = int(next_page) if next_page else page + 1
            if following <= page or following > 10000:
                raise FactoryError("tracker_pagination_error", "Invalid provider pagination")
            page = following

    async def boards(self):
        return await self.pages(f"{self.root}/boards")

    async def scope(self):
        if self._scope is None:
            board, _ = await self.request("GET", f"{self.root}/boards/{self.provider['board_id']}")
            lists = await self.pages(f"{self.root}/boards/{self.provider['board_id']}/lists")
            # Do not silently broaden boards with unsupported edition-specific filters.
            if board.get("iteration") or board.get("iteration_id") or any(x.get("status") for x in lists):
                raise FactoryError(
                    "unsupported_board_scope", "Iteration/status boards are not supported in v1"
                )
            self._scope = board
        await self.current_user()
        return self._scope

    def filters(self):
        board = self._scope
        result = {"scope": "all"}
        labels = board.get("labels") or []
        if labels:
            result["labels"] = ",".join(x["name"] if isinstance(x, dict) else x for x in labels)
        milestone = board.get("milestone") or {}
        if milestone.get("id", 0) > 0:
            result["milestone"] = milestone["title"]
        if board.get("weight") is not None and board.get("weight") != -1:
            result["weight"] = board["weight"]
        assignee = board.get("assignee") or {}
        if assignee.get("id"):
            result["assignee_id"] = assignee["id"]
        return result

    def in_scope(self, item):
        board = self._scope
        wanted = {x["name"] if isinstance(x, dict) else x for x in board.get("labels") or []}
        if not wanted.issubset(set(item.get("labels") or [])):
            return False
        milestone = board.get("milestone") or {}
        if milestone.get("id", 0) > 0 and (item.get("milestone") or {}).get("id") != milestone["id"]:
            return False
        assignee = (board.get("assignee") or {}).get("id")
        if assignee and assignee not in [x.get("id") for x in item.get("assignees", [])]:
            return False
        weight = board.get("weight")
        return weight in {None, -1} or item.get("weight") == weight

    def to_issue(self, item):
        if not self.in_scope(item):
            return None
        own = any(str(x.get("id")) == str(self._user["id"]) for x in item.get("assignees", []))
        labels = item.get("labels") or []
        columns = normalize(self.provider.get("active_columns", []))
        project = str(item["project_id"])
        iid = str(item["iid"])
        return Issue(
            id=f"gl:{self.instance}:{project}:{iid}",
            identifier=f"GL-{self.instance}-{project}-{iid}",
            title=item["title"],
            state=item["state"],
            description=item.get("description"),
            priority=None,
            dispatchable=own
            and not item.get("blocked", False)
            and (not columns or bool(columns & normalize(labels))),
            assignee_id=str(self._user["id"]) if own else None,
            url=item.get("web_url"),
            board_url=(
                item.get("web_url", "").split("/-/issues/")[0] or f"{self.url}/{self.provider['project']}"
            )
            + f"/-/boards/{self.provider['board_id']}",
            labels=labels,
            created_at=optional_time(item.get("created_at")),
            updated_at=optional_time(item.get("updated_at")),
            native_ref={"project_id": project, "iid": iid, "board_id": self.provider["board_id"]},
        )

    async def fetch_issues_by_states(self, states):
        if not states:
            return []
        await self.scope()
        result = []
        for state in sorted(normalize(states)):
            if state not in {"opened", "closed"}:
                raise FactoryError("tracker_config_error", "GitLab states must be opened or closed")
            result.extend(await self.pages(f"{self.root}/issues", {**self.filters(), "state": state}))
        return self.normalize_records(result)

    async def fetch_issues_by_ids(self, ids):
        if not ids:
            return []
        await self.scope()
        iids = []
        for identifier in set(ids):
            parts = identifier.split(":")
            if len(parts) != 4 or parts[:2] != ["gl", self.instance] or not parts[-1].isdigit():
                raise FactoryError("invalid_issue_id", "Issue belongs to another provider instance")
            iids.append(parts[-1])
        records = []
        for offset in range(0, len(iids), 100):
            records.extend(
                await self.pages(
                    f"{self.root}/issues",
                    {"scope": "all", "state": "all", "iids[]": iids[offset : offset + 100]},
                )
            )
        result = self.normalize_records(records, strict=True)
        return [issue for issue in result if issue.id in set(ids)]


class GitHubAdapter(HTTPTracker):
    """Issues of one GitHub repository. Read-only: never edits issues or pushes branches."""

    API_VERSION = "2022-11-28"

    def __init__(self, config, secrets, transport=None):
        provider = {"url": "https://api.github.com", **config.provider}
        super().__init__(config.model_copy(update={"provider": provider}), secrets, transport)
        self.require("repository")
        owner, _, name = str(self.provider["repository"]).strip().partition("/")
        if not owner or not name or "/" in name:
            raise FactoryError("tracker_config_error", "GitHub repository must be owner/name")
        self.root = f"/repos/{quote(owner, safe='')}/{quote(name, safe='')}"

    def configure_auth(self, token):
        self.client.headers.update(
            {
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": self.API_VERSION,
            }
        )

    async def current_user(self):
        if self._user is None:
            self._user, _ = await self.request("GET", "/user")
        return {"id": str(self._user["id"]), "name": self._user.get("name") or self._user.get("login")}

    async def pages(self, path, params=None):
        result, url = [], path
        params = {**(params or {}), "per_page": 100}
        for _ in range(1000):
            data, headers = await self.request("GET", url, params=params)
            if not isinstance(data, list):
                raise FactoryError("tracker_payload_error", "Expected a paginated list")
            result.extend(data)
            following = httpx.Response(200, headers=headers).links.get("next", {}).get("url")
            if not following:
                return result
            # Follow only links on the configured host, never toward another origin.
            if not following.startswith(self.url + "/"):
                raise FactoryError("tracker_pagination_error", "Invalid provider pagination")
            url, params = following.removeprefix(self.url), None
        raise FactoryError("tracker_pagination_error", "Repository exceeds safety pagination limit")

    async def scope(self):
        if self._scope is None:
            self._scope, _ = await self.request("GET", self.root)
        await self.current_user()
        return self._scope

    async def boards(self):
        repository = await self.scope()
        return [{"id": str(repository["id"]), "name": repository["full_name"] + " (issues)"}]

    async def open_pull_request(self, *, head, base, title, body):
        """Create the pull request, or return the open one already tracking this branch."""
        owner = self._scope["owner"]["login"]
        existing, _ = await self.request(
            "GET", f"{self.root}/pulls", params={"head": f"{owner}:{head}", "state": "open"}
        )
        if existing:
            return existing[0]
        created, _ = await self.request(
            "POST",
            f"{self.root}/pulls",
            json={"title": title, "head": head, "base": base, "body": body},
            missing=(422,),
        )
        if created is None:
            raise FactoryError(
                "publish_error", f"GitHub refused the pull request: check that branch {base!r} exists"
            )
        return created

    def to_issue(self, item):
        if "pull_request" in item:  # The issues API also lists pull requests.
            return None
        own = any(str(x.get("id")) == str(self._user["id"]) for x in item.get("assignees") or [])
        labels = [x["name"] if isinstance(x, dict) else x for x in item.get("labels") or []]
        wanted = normalize(self.provider.get("active_labels", []))
        repository = str(self._scope["id"])
        number = str(item["number"])
        return Issue(
            id=f"gh:{self.instance}:{repository}:{number}",
            identifier=f"GH-{self.instance}-{repository}-{number}",
            title=item["title"],
            state=item["state"],
            description=item.get("body"),
            priority=None,
            dispatchable=own and (not wanted or bool(wanted & normalize(labels))),
            assignee_id=str(self._user["id"]) if own else None,
            url=item.get("html_url"),
            board_url=self._scope.get("html_url", "") + "/issues",
            labels=labels,
            created_at=optional_time(item.get("created_at")),
            updated_at=optional_time(item.get("updated_at")),
            native_ref={
                "repository": self._scope["full_name"],
                "repository_id": repository,
                "number": number,
            },
        )

    async def fetch_issues_by_states(self, states):
        if not states:
            return []
        await self.scope()
        result = []
        for state in sorted(normalize(states)):
            if state not in {"open", "closed"}:
                raise FactoryError("tracker_config_error", "GitHub states must be open or closed")
            result.extend(await self.pages(f"{self.root}/issues", {"state": state}))
        return self.normalize_records(result)

    async def fetch_issues_by_ids(self, ids):
        if not ids:
            return []
        await self.scope()
        numbers = []
        for identifier in set(ids):
            parts = identifier.split(":")
            if len(parts) != 4 or parts[:2] != ["gh", self.instance] or not parts[3].isdigit():
                raise FactoryError("invalid_issue_id", "Issue belongs to another provider instance")
            # An issue of a previously configured repository is no longer visible here.
            if parts[2] == str(self._scope["id"]):
                numbers.append(parts[3])
        records = []
        for number in sorted(numbers, key=int):
            # Deleted (404/410) or transferred (301) issues are reported as missing.
            record, _ = await self.request("GET", f"{self.root}/issues/{number}", missing=(301, 404, 410))
            if record is not None:
                records.append(record)
        return self.normalize_records(records, strict=True)


def wiql_string(value):
    return "'" + str(value).replace("'", "''") + "'"


class AzureAdapter(HTTPTracker):
    def __init__(self, config, secrets, transport=None):
        super().__init__(config, secrets, transport)
        self.require("project", "team", "board_id", "backlog_id")
        self.project = str(self.provider["project"])
        self.root = "/" + quote(self.project, safe="")
        self.team_root = self.root + "/" + quote(str(self.provider["team"]), safe="")

    def configure_auth(self, token):
        self.client.auth = httpx.BasicAuth("", token)

    async def current_user(self):
        if self._user is None:
            payload, _ = await self.request(
                "GET", "/_apis/connectionData", params={"api-version": "7.1-preview.1"}
            )
            self._user = payload["authorizedUser"]
        return {"id": str(self._user["id"]), "name": self._user.get("providerDisplayName")}

    async def boards(self):
        data, _ = await self.request(
            "GET", self.team_root + "/_apis/work/boards", params={"api-version": "7.1"}
        )
        return data["value"]

    async def scope(self):
        if self._scope is None:
            params = {"api-version": "7.1"}
            areas, _ = await self.request(
                "GET", self.team_root + "/_apis/work/teamsettings/teamfieldvalues", params=params
            )
            backlog, _ = await self.request(
                "GET",
                self.team_root + "/_apis/work/backlogs/" + quote(str(self.provider["backlog_id"]), safe=""),
                params=params,
            )
            board, _ = await self.request(
                "GET",
                self.team_root + "/_apis/work/boards/" + quote(str(self.provider["board_id"]), safe=""),
                params=params,
            )
            self._scope = {
                "areas": areas["values"],
                "types": [x["name"] for x in backlog["workItemTypes"]],
                "column": (board.get("fields", {}).get("columnField") or {}).get("referenceName"),
                "board": board,
            }
        await self.current_user()
        return self._scope

    def in_scope(self, fields):
        area = fields.get("System.AreaPath", "")
        return (
            fields.get("System.TeamProject", "").lower() == self.project.lower()
            and fields.get("System.WorkItemType") in self._scope["types"]
            and any(
                area == x["value"] or (x.get("includeChildren") and area.startswith(x["value"] + "\\"))
                for x in self._scope["areas"]
            )
        )

    def to_issue(self, item):
        fields = item["fields"]
        if not self.in_scope(fields):
            return None
        native_id = str(item["id"])
        assigned = fields.get("System.AssignedTo") or {}
        own = isinstance(assigned, dict) and str(assigned.get("id")).lower() == str(self._user["id"]).lower()
        columns = normalize(self.provider.get("active_columns", []))
        column = fields.get(self._scope["column"], "") if self._scope["column"] else ""
        return Issue(
            id=f"ado:{self.instance}:{native_id}",
            identifier=f"ADO-{self.instance}-{native_id}",
            title=fields["System.Title"],
            state=fields["System.State"],
            description=fields.get("System.Description"),
            priority=optional_priority(fields.get("Microsoft.VSTS.Common.Priority")),
            dispatchable=own and (not columns or str(column).strip().lower() in columns),
            assignee_id=str(assigned.get("id")) if isinstance(assigned, dict) else None,
            url=f"{self.url}{self.root}/_workitems/edit/{native_id}",
            board_url=f"{self.url}{self.team_root}/_boards/board/t/"
            + quote(str(self.provider["team"]), safe="")
            + "/"
            + quote(self._scope["board"].get("name", ""), safe=""),
            labels=str(fields.get("System.Tags") or "").split(";"),
            created_at=optional_time(fields.get("System.CreatedDate")),
            updated_at=optional_time(fields.get("System.ChangedDate")),
            native_ref={
                "work_item_id": native_id,
                "project": self.project,
                "column": column,
                "revision": item.get("rev"),
            },
        )

    async def batch(self, native_ids):
        records = []
        for offset in range(0, len(native_ids), 200):
            data, _ = await self.request(
                "POST",
                self.root + "/_apis/wit/workitemsbatch",
                params={"api-version": "7.1"},
                json={"ids": native_ids[offset : offset + 200], "errorPolicy": "Omit"},
            )
            records.extend(data["value"])
        return records

    async def fetch_issues_by_states(self, states):
        if not states:
            return []
        await self.scope()
        areas = " OR ".join(
            "[System.AreaPath] " + ("UNDER " if a.get("includeChildren") else "= ") + wiql_string(a["value"])
            for a in self._scope["areas"]
        )
        if not areas or not self._scope["types"]:
            raise FactoryError("tracker_config_error", "Board has no configured areas or work item types")
        conditions = (
            f"[System.TeamProject] = {wiql_string(self.project)} AND ({areas}) AND "
            "[System.WorkItemType] IN (" + ",".join(map(wiql_string, self._scope["types"])) + ") AND "
            "[System.State] IN (" + ",".join(map(wiql_string, states)) + ")"
        )
        records, last = [], 0
        for _ in range(1000):
            query = f"SELECT [System.Id] FROM WorkItems WHERE {conditions} AND [System.Id] > {last} ORDER BY [System.Id]"
            page, _ = await self.request(
                "POST",
                self.team_root + "/_apis/wit/wiql",
                params={"api-version": "7.1", "$top": 500},
                json={"query": query},
            )
            ids = [x["id"] for x in page["workItems"]]
            if not ids:
                return self.normalize_records(records)
            if min(ids) <= last:
                raise FactoryError("tracker_pagination_error", "WIQL did not advance")
            records.extend(await self.batch(ids))
            last = max(ids)
            if len(ids) < 500:
                return self.normalize_records(records)
        raise FactoryError("tracker_pagination_error", "Board exceeds safety pagination limit")

    async def fetch_issues_by_ids(self, ids):
        if not ids:
            return []
        await self.scope()
        native_ids = []
        for identifier in set(ids):
            parts = identifier.split(":")
            if len(parts) != 3 or parts[:2] != ["ado", self.instance] or not parts[2].isdigit():
                raise FactoryError("invalid_issue_id", "Issue belongs to another provider instance")
            native_ids.append(int(parts[2]))
        return self.normalize_records(await self.batch(native_ids), strict=True)


class DemoAdapter:
    def __init__(self):
        self.issues = [
            Issue(
                id=f"demo:{i}",
                identifier=f"DEMO-{i}",
                title=title,
                state="Ready",
                description=description,
                priority=i,
                dispatchable=True,
                assignee_id="demo-user",
                labels=["demo"],
                url="https://example.com/tickets/" + str(i),
            )
            for i, title, description in [
                (
                    1,
                    "Ajouter une fonction de salutation",
                    "Créer greet(name), tester les noms vides et documenter le comportement.",
                ),
                (
                    2,
                    "Améliorer la validation des entrées",
                    "Rejeter les valeurs manquantes avec un message explicite.",
                ),
                (
                    3,
                    "Documenter le démarrage du projet",
                    "Ajouter les commandes d'installation et de test au README.",
                ),
            ]
        ]

    async def current_user(self):
        return {"id": "demo-user", "name": "Utilisateur de démonstration"}

    async def boards(self):
        return [{"id": "demo", "name": "Board de démonstration"}]

    async def fetch_issues_by_states(self, states):
        return [issue for issue in self.issues if issue.state.lower() in normalize(states)]

    async def fetch_issues_by_ids(self, ids):
        return [issue for issue in self.issues if issue.id in ids]

    async def close(self):
        pass


def build_tracker(config: TrackerConfig, secrets: Secrets, *, demo=False, transport=None):
    if config.kind == "demo":
        if not demo:
            raise FactoryError("demo_disabled", "Demo sources require --demo")
        return DemoAdapter()
    if config.kind not in TRACKERS:
        raise FactoryError("tracker_config_error", f"Unsupported tracker kind: {config.kind}")
    return TRACKERS[config.kind](config, secrets, transport)


TRACKERS = {"azure_devops": AzureAdapter, "github": GitHubAdapter, "gitlab": GitLabAdapter}


def register_tracker(kind, factory):
    """Register a provider without changing the scheduler or workflow schema."""
    if not kind.strip() or kind in TRACKERS or kind == "demo":
        raise ValueError("Tracker kind must be new and non-empty")
    TRACKERS[kind] = factory
