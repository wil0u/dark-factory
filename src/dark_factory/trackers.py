from __future__ import annotations

import html
import json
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


def issue_labels(labels, active):
    """Labels of a new ticket: the user's, plus the first active label if none matches."""
    result = []
    for label in labels:
        if label.strip() and label.strip().lower() not in {x.lower() for x in result}:
            result.append(label.strip())
    if active and not normalize(active) & normalize(result):
        result.append(str(active[0]).strip())
    return result


def markdown_html(text):
    """Azure DevOps stores descriptions as HTML: keep the Markdown readable, never interpreted."""
    return html.escape(text or "").replace("\n", "<br>")


class HTTPTracker:
    can_create = True
    WRITE_DENIED = "The token cannot create tickets on this tracker"
    COMMENT_DENIED = "The token cannot comment on tickets of this tracker"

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
            error = FactoryError(
                "tracker_auth_error" if response.status_code in {401, 403} else "tracker_http_error",
                f"Provider returned HTTP {response.status_code}",
                retryable=response.status_code >= 500,
            )
            error.status = response.status_code
            raise error
        try:
            if response.status_code == 204:
                return None, response.headers
            return response.json(), response.headers
        except ValueError as exc:
            raise FactoryError("tracker_payload_error", "Provider returned invalid JSON") from exc

    async def write(self, method, path, *, denied=None, refused=None, **kwargs):
        """A request that changes the tracker: a refusal names the missing token permission."""
        try:
            return await self.request(method, path, **kwargs)
        except FactoryError as exc:
            status = getattr(exc, "status", None)
            # Without write access, providers answer 401/403, or 404 to hide a private project.
            if status in {401, 403, 404}:
                raise FactoryError("tracker_write_denied", denied or self.WRITE_DENIED) from exc
            if status and 400 <= status < 500:
                code, message = refused or ("issue_create_error", "The tracker refused the ticket")
                raise FactoryError(code, f"{message} (HTTP {status})") from exc
            raise

    async def assign(self, issue, method, path, **kwargs):
        updated, _ = await self.write(
            method,
            path,
            denied="The token cannot assign tickets on this tracker",
            refused=("assignment_failed", "The tracker refused the assignment"),
            **kwargs,
        )
        result = self.normalize_records([updated], strict=True)
        if not result or result[0].id != issue.id or result[0].assignee_id != str(self._user["id"]):
            raise FactoryError("assignment_failed", "The tracker did not confirm the assignment")
        return result[0]

    async def comment(self, path, **kwargs):
        """Posts a comment on a ticket."""
        created, _ = await self.write(
            "POST",
            path,
            denied=self.COMMENT_DENIED,
            refused=("comment_error", "The tracker refused the comment"),
            **kwargs,
        )
        return created or {}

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
    async def remove_labels(self, issue, labels):
        if not await self.fetch_issues_by_ids([issue.id]):
            raise FactoryError("issue_not_found", "Ticket introuvable pour le retrait des tags.")
        path = f"{self.root}/issues/{quote(str(issue.native_ref['iid']), safe='')}"
        current, _ = await self.request("GET", path)
        selected = [
            label for label in current.get("labels", []) if label.strip().lower() in normalize(labels)
        ]
        if selected:
            await self.write(
                "PUT",
                path,
                json={"remove_labels": ",".join(selected)},
                denied="Le token GitLab ne permet pas de retirer les tags.",
            )

    WRITE_DENIED = "The GitLab token cannot create issues: it needs the api scope and at least Planner access"
    COMMENT_DENIED = "The GitLab token cannot comment on issues: it needs the api scope"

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
            unassigned=item.get("assignees") == [],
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

    async def create_issue(self, title, description, labels):
        """Creates an issue on the board, assigned to the token's user so that it is launchable."""
        board = await self.scope()
        wanted = [x["name"] if isinstance(x, dict) else x for x in board.get("labels") or []]
        payload = {
            "title": title,
            "description": description or "",
            "labels": ",".join(issue_labels([*labels, *wanted], self.provider.get("active_columns", []))),
            "assignee_ids": [self._user["id"]],
        }
        milestone = board.get("milestone") or {}
        if milestone.get("id", 0) > 0:
            payload["milestone_id"] = milestone["id"]
        if board.get("weight") is not None and board.get("weight") != -1:
            payload["weight"] = board["weight"]
        created, _ = await self.write("POST", f"{self.root}/issues", json=payload)
        issue = self.normalize_records([created], strict=True)
        if not issue:
            raise FactoryError("issue_out_of_scope", "The issue was created but is outside the board scope")
        return issue[0]

    async def assign_to_me(self, issue):
        # REST replaces the entire list, including assignments made since our last read.
        project = str(self.provider["project"])
        if project.isdigit():
            info, _ = await self.request("GET", self.root)
            project = info["path_with_namespace"]
        result, _ = await self.write(
            "POST",
            "/api/graphql",
            denied="The GitLab token cannot assign issues: check the api scope and project role",
            refused=("assignment_failed", "GitLab refused the assignment"),
            json={
                "query": """
                    mutation Assign($input: IssueSetAssigneesInput!) {
                        issueSetAssignees(input: $input) { errors }
                    }
                """,
                "variables": {
                    "input": {
                        "projectPath": project,
                        "iid": issue.native_ref["iid"],
                        "assigneeUsernames": [self._user["username"]],
                        "operationMode": "APPEND",
                    },
                },
            },
        )
        outcome = (result.get("data") or {}).get("issueSetAssignees")
        if result.get("errors") or not outcome or outcome.get("errors"):
            raise FactoryError(
                "assignment_failed", "GitLab refused the assignment. Check the token permissions."
            )
        updated = await self.fetch_issues_by_ids([issue.id])
        if not updated or updated[0].assignee_id != str(self._user["id"]):
            raise FactoryError("assignment_failed", "GitLab did not confirm the assignment")
        return updated[0]

    async def update_description(self, issue, description):
        ref = issue.native_ref
        project = quote(str(ref["project_id"]), safe="")
        iid = quote(str(ref["iid"]), safe="")
        await self.write(
            "PUT",
            f"/api/v4/projects/{project}/issues/{iid}",
            json={"description": description},
            denied="GitLab requires API write access to edit the ticket",
            refused=("issue_edit_error", "GitLab refused the updated description"),
        )
        return {"url": issue.url}

    async def add_comment(self, issue, body):
        ref = issue.native_ref
        note = await self.comment(
            f"/api/v4/projects/{quote(str(ref['project_id']), safe='')}/issues/{quote(str(ref['iid']), safe='')}/notes",
            json={"body": body},
        )
        return {"url": f"{issue.url}#note_{note['id']}" if issue.url and note.get("id") else issue.url}

    async def check_write(self):
        token, _ = await self.request("GET", "/api/v4/personal_access_tokens/self", missing=(404,))
        if token is not None and "api" not in (token.get("scopes") or []):
            return {"ready": False, "message": "The token lacks the api scope: tickets cannot be created"}
        project, _ = await self.request("GET", self.root)
        permissions = project.get("permissions") or {}
        level = max(
            (permissions.get(key) or {}).get("access_level") or 0
            for key in ("project_access", "group_access")
        )
        if level and level < 15:
            return {
                "ready": False,
                "message": "Guest access: GitLab would drop the labels and assignee of new issues",
            }
        return {"ready": True, "message": "Issues can be created"}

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
    async def remove_labels(self, issue, labels):
        current = await self.fetch_issues_by_ids([issue.id])
        if not current:
            raise FactoryError("issue_not_found", "Ticket introuvable pour le retrait des tags.")
        path = f"{self.root}/issues/{quote(str(issue.native_ref['number']), safe='')}/labels"
        existing = await self.pages(path)
        for label in existing:
            name = label["name"]
            if name.strip().lower() in normalize(labels):
                await self.write(
                    "DELETE",
                    path + "/" + quote(name, safe=""),
                    denied="Le token GitHub ne permet pas de retirer les tags.",
                )

    """Issues of one GitHub repository. Writes only on an explicit operator action."""

    API_VERSION = "2022-11-28"
    WRITE_DENIED = "The GitHub token cannot create issues: grant Issues read and write on this repository"
    COMMENT_DENIED = (
        "The GitHub token cannot comment on issues: grant Issues read and write on this repository"
    )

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

    async def create_issue(self, title, description, labels):
        """Creates an issue assigned to the token's user, with an active label so that it is launchable."""
        await self.scope()
        created, _ = await self.write(
            "POST",
            f"{self.root}/issues",
            json={
                "title": title,
                "body": description or "",
                "labels": issue_labels(labels, self.provider.get("active_labels", [])),
                "assignees": [self._user["login"]],
            },
            missing=(410,),
        )
        if created is None:
            raise FactoryError("issue_create_error", "Issues are disabled on this repository")
        return self.normalize_records([created], strict=True)[0]

    async def assign_to_me(self, issue):
        return await self.assign(
            issue,
            "POST",
            f"{self.root}/issues/{issue.native_ref['number']}/assignees",
            json={"assignees": [self._user["login"]]},
        )

    async def update_description(self, issue, description):
        number = quote(str(issue.native_ref["number"]), safe="")
        await self.write(
            "PATCH",
            f"{self.root}/issues/{number}",
            json={"body": description},
            denied="GitHub requires Issues read and write to edit the ticket",
            refused=("issue_edit_error", "GitHub refused the updated description"),
        )
        return {"url": issue.url}

    async def add_comment(self, issue, body):
        number = quote(str(issue.native_ref["number"]), safe="")
        created = await self.comment(f"{self.root}/issues/{number}/comments", json={"body": body})
        return {"url": created.get("html_url") or issue.url}

    async def check_write(self):
        repository = await self.scope()
        if repository.get("has_issues") is False:
            return {"ready": False, "message": "Issues are disabled on this repository"}
        # An issue without a title is refused after the permission check: nothing is created.
        try:
            await self.write("POST", f"{self.root}/issues", json={}, missing=(422,))
        except FactoryError as exc:
            if exc.code != "tracker_write_denied":
                raise
            return {"ready": False, "message": self.WRITE_DENIED}
        permissions = repository.get("permissions") or {}
        if permissions and not any(permissions.get(k) for k in ("admin", "maintain", "push")):
            return {
                "ready": False,
                "message": "Read access only: GitHub would drop the labels and assignee of new issues",
            }
        return {"ready": True, "message": "Issues can be created"}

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
            unassigned=item.get("assignees") == [],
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
    async def remove_labels(self, issue, labels):
        if not await self.fetch_issues_by_ids([issue.id]):
            raise FactoryError("issue_not_found", "Ticket introuvable pour le retrait des tags.")
        path = f"{self.root}/_apis/wit/workitems/{quote(str(issue.native_ref['work_item_id']), safe='')}"
        for attempt in range(3):
            current, _ = await self.request("GET", path, params={"api-version": "7.1"})
            existing = [
                tag.strip() for tag in (current["fields"].get("System.Tags") or "").split(";") if tag.strip()
            ]
            kept = [tag for tag in existing if tag.lower() not in normalize(labels)]
            if kept == existing:
                return
            try:
                await self.request(
                    "PATCH",
                    path,
                    params={"api-version": "7.1"},
                    headers={"Content-Type": "application/json-patch+json"},
                    json=[
                        {"op": "test", "path": "/rev", "value": current["rev"]},
                        {"op": "add", "path": "/fields/System.Tags", "value": "; ".join(kept)}
                        if kept
                        else {"op": "remove", "path": "/fields/System.Tags"},
                    ],
                )
                return
            except FactoryError as exc:
                status = getattr(exc, "status", None)
                if status in {401, 403}:
                    raise FactoryError(
                        "tracker_write_denied",
                        f"Azure DevOps refuse le retrait des tags (HTTP {status}). "
                        "Vérifiez le jeton, le droit Work items en lecture et écriture "
                        "(vso.work_write) et les permissions de modification du ticket.",
                    ) from exc
                if status not in {409, 412}:
                    raise
                if attempt == 2:
                    raise FactoryError(
                        "tag_revision_conflict",
                        "Les tags Azure ont changé ; retrait différé.",
                        retryable=True,
                    ) from exc

    WRITE_DENIED = (
        "The Azure DevOps token cannot create work items: it needs Work items read and write (vso.work_write)"
    )
    COMMENT_DENIED = "The Azure DevOps token cannot comment on work items: it needs Work items read and write (vso.work_write)"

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
            types = [x["name"] for x in backlog["workItemTypes"]]
            # Teams may manage bugs separately from their product backlog.
            product = str(self.provider["backlog_id"]).lower() == "microsoft.requirementcategory"
            include_bugs = self.provider.get("include_bugs", product)
            if not isinstance(include_bugs, bool):
                raise FactoryError("tracker_config_error", "include_bugs must be true or false")
            if types and include_bugs and "bug" not in normalize(types):
                types.append("Bug")
            self._scope = {
                "areas": areas["values"],
                "default_area": areas.get("defaultValue"),
                "types": types,
                "column": (board.get("fields", {}).get("columnField") or {}).get("referenceName"),
                "board": board,
            }
        await self.current_user()
        return self._scope

    def new_item(self, title, description="", labels=()):
        """JSON-Patch of a new work item: type, area and iteration come from the source."""
        scope = self._scope
        kind = self.provider.get("work_item_type") or (scope["types"] or [""])[0]
        area = (
            self.provider.get("area_path")
            or scope.get("default_area")
            or (scope["areas"] or [{}])[0].get("value")
        )
        if not kind or not area:
            raise FactoryError(
                "tracker_config_error", "Set work_item_type and area_path to create work items"
            )
        fields = {"System.Title": title, "System.AreaPath": area}
        if description:
            fields["System.Description"] = markdown_html(description)
        if self.provider.get("iteration_path"):
            fields["System.IterationPath"] = self.provider["iteration_path"]
        tags = issue_labels(labels, [])
        if tags:
            fields["System.Tags"] = "; ".join(tags)
        return kind, [
            {"op": "add", "path": f"/fields/{name}", "value": value} for name, value in fields.items()
        ]

    def identity(self):
        """The name Azure DevOps accepts in System.AssignedTo: the account's unique name."""
        account = (self._user.get("properties") or {}).get("Account") or {}
        return account.get("$value") or self._user.get("providerDisplayName")

    async def post_item(self, kind, operations, **params):
        return await self.write(
            "POST",
            f"{self.root}/_apis/wit/workitems/${quote(kind, safe='')}",
            params={"api-version": "7.1", **params},
            content=json.dumps(operations),
            headers={"Content-Type": "application/json-patch+json"},
        )

    async def create_issue(self, title, description, labels):
        await self.scope()
        kind, operations = self.new_item(title, description, labels)
        assignee = self.identity()
        if assignee:
            operations.append({"op": "add", "path": "/fields/System.AssignedTo", "value": assignee})
        created, _ = await self.post_item(kind, operations)
        issue = self.normalize_records([created], strict=True)
        if not issue:
            raise FactoryError("issue_out_of_scope", "The work item was created outside the team's board")
        return issue[0]

    async def assign_to_me(self, issue):
        revision = issue.native_ref.get("revision")
        identity = self.identity()
        if not identity or revision is None:
            raise FactoryError("assignment_failed", "Missing Azure DevOps identity or work item revision")
        return await self.assign(
            issue,
            "PATCH",
            f"{self.root}/_apis/wit/workitems/{issue.native_ref['work_item_id']}",
            params={"api-version": "7.1"},
            headers={"Content-Type": "application/json-patch+json"},
            json=[
                {"op": "test", "path": "/rev", "value": revision},
                {"op": "add", "path": "/fields/System.AssignedTo", "value": identity},
            ],
        )

    async def update_description(self, issue, description):
        native_id = quote(str(issue.native_ref["work_item_id"]), safe="")
        revision = issue.native_ref.get("revision")
        if revision is None:
            raise FactoryError("issue_edit_error", "Missing work item revision")
        await self.write(
            "PATCH",
            f"{self.root}/_apis/wit/workItems/{native_id}",
            params={"api-version": "7.1"},
            headers={"Content-Type": "application/json-patch+json"},
            json=[
                {"op": "test", "path": "/rev", "value": revision},
                {"op": "add", "path": "/fields/System.Description", "value": markdown_html(description)},
            ],
            refused=("issue_edit_error", "Azure DevOps refused the updated description"),
        )
        return {"url": issue.url}

    async def add_comment(self, issue, body):
        native_id = quote(str(issue.native_ref["work_item_id"]), safe="")
        await self.comment(
            f"{self.root}/_apis/wit/workItems/{native_id}/comments",
            params={"api-version": "7.1-preview.4"},
            json={"text": markdown_html(body)},
        )
        return {"url": issue.url}

    async def check_write(self):
        await self.scope()
        kind, operations = self.new_item("Dark Factory write check")
        try:
            await self.post_item(kind, operations, validateOnly="true")  # Validated, never saved.
        except FactoryError as exc:
            if exc.code != "tracker_write_denied":
                raise
            return {"ready": False, "message": self.WRITE_DENIED}
        return {"ready": True, "message": f"Work items ({kind}) can be created"}

    def in_scope(self, fields):
        area = fields.get("System.AreaPath", "")
        return (
            fields.get("System.TeamProject", "").lower() == self.project.lower()
            and str(fields.get("System.WorkItemType")).lower() in normalize(self._scope["types"])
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
        description = fields.get("System.Description")
        if not description and fields["System.WorkItemType"].lower() == "bug":
            description = fields.get("Microsoft.VSTS.TCM.ReproSteps")
        return Issue(
            id=f"ado:{self.instance}:{native_id}",
            identifier=f"ADO-{self.instance}-{native_id}",
            title=fields["System.Title"],
            state=fields["System.State"],
            description=description,
            priority=optional_priority(fields.get("Microsoft.VSTS.Common.Priority")),
            dispatchable=own and (not columns or str(column).strip().lower() in columns),
            assignee_id=str(self._user["id"])
            if own
            else (assigned.get("id") if isinstance(assigned, dict) else None),
            unassigned=not assigned,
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
    can_create = True

    async def remove_labels(self, issue, labels):
        for current in self.issues:
            if current.id == issue.id:
                current.labels = [tag for tag in current.labels if tag not in normalize(labels)]

    def __init__(self):
        self.comments: dict[str, list[str]] = {}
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

    async def create_issue(self, title, description, labels):
        number = len(self.issues) + 1
        issue = Issue(
            id=f"demo:{number}",
            identifier=f"DEMO-{number}",
            title=title,
            state="Ready",
            description=description or None,
            dispatchable=True,
            assignee_id="demo-user",
            labels=issue_labels([*labels, "demo"], []),
            url=f"https://example.com/tickets/{number}",
        )
        self.issues.append(issue)
        return issue

    async def update_description(self, issue, description):
        issue.description = description
        return {"url": issue.url}

    async def add_comment(self, issue, body):
        self.comments.setdefault(issue.id, []).append(body)
        return {"url": issue.url}

    async def fetch_issues_by_states(self, states):
        return [issue for issue in self.issues if issue.state.lower() in normalize(states)]

    async def fetch_issues_by_ids(self, ids):
        return [issue for issue in self.issues if issue.id in ids]

    async def close(self):
        pass


async def write_checks(adapters: dict) -> list[dict]:
    """Doctor checks: can each source's token create tickets? Never blocks readiness."""
    checks = []
    for source_id, adapter in adapters.items():
        if not getattr(adapter, "check_write", None):
            continue
        try:
            result = await adapter.check_write()
        except FactoryError as exc:
            result = {"ready": False, "message": exc.message}
        except Exception as exc:
            result = {"ready": False, "message": f"Check failed ({type(exc).__name__})"}
        checks.append({"name": f"{source_id} · ticket creation", "optional": True, **result})
    return checks


def build_tracker(config: TrackerConfig, secrets: Secrets, *, demo=False, transport=None):
    if config.kind == "demo":
        if not demo:
            raise FactoryError("demo_disabled", "Demo sources require --demo")
        return DemoAdapter()
    if config.kind not in TRACKERS:
        raise FactoryError("tracker_config_error", f"Unsupported tracker kind: {config.kind}")
    return TRACKERS[config.kind](config, secrets, transport)


def microsoft(name):
    """Microsoft 365 adapters subclass HTTPTracker: their module is loaded on first use."""

    def factory(config, secrets, transport=None):
        from . import microsoft as module

        return getattr(module, name)(config, secrets, transport)

    return factory


def excel_file(config, secrets, transport=None):
    """A local Excel file, such as a SharePoint file synchronized by OneDrive: no token, read-only."""
    from .excel_file import ExcelFileAdapter

    return ExcelFileAdapter(config)


TRACKERS = {
    "azure_devops": AzureAdapter,
    "github": GitHubAdapter,
    "gitlab": GitLabAdapter,
    "m365_excel": microsoft("ExcelAdapter"),
    "m365_list": microsoft("SharePointListAdapter"),
    "excel_file": excel_file,
}


def register_tracker(kind, factory):
    """Register a provider without changing the scheduler or workflow schema."""
    if not kind.strip() or kind in TRACKERS or kind == "demo":
        raise ValueError("Tracker kind must be new and non-empty")
    TRACKERS[kind] = factory
