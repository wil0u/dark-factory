"""Trusted RPC entry point executed INSIDE a job container. No host paths accepted."""

import base64
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path("/workspace")
TERMINALS = Path("/tmp/df-terminals")
LIMIT = 10 * 1024 * 1024


SKILLS = Path("/df-skills")


def confined(value, read=False):
    path = Path(value)
    if not path.is_absolute():
        raise ValueError("ACP paths must be absolute")
    resolved = path.resolve()
    if read and resolved.is_relative_to(SKILLS) and SKILLS.is_dir() and not SKILLS.is_symlink():
        return resolved
    if not resolved.is_relative_to(ROOT.resolve()):
        raise ValueError("Path is outside this workspace")
    return resolved


DOCUMENT_BYTES = 10 * 1024 * 1024
DOCUMENT_FILES = 200


def document_path(value):
    parts = value.split("/")
    for part in parts:
        name = part.casefold()
        if (
            not part
            or part.startswith(".")
            or part.endswith((" ", "."))
            or any(c in part for c in "\\:%?#")
            or not part.isprintable()
            or name.startswith(("secret", "credential", "id_rsa", "id_ed25519", "id_ecdsa"))
            or name.endswith((".key", ".pem", ".p12", ".pfx", ".env", ".kdbx"))
        ):
            raise ValueError("Unsafe document path")
    return value


def document(root, path, entrypoint):
    """Also used locally. Reject links at every level before opening files."""
    if root.is_symlink():
        raise ValueError("Invalid worktree")
    root = root.resolve(strict=True)
    target = root
    for part in document_path(path).split("/"):
        target /= part
        if target.is_symlink() or target.resolve() != target:
            raise ValueError("Document links forbidden")
    folder = target.is_dir()
    if folder != bool(entrypoint):
        raise ValueError("Only directories require an entrypoint")
    entry = document_path(entrypoint) if folder else target.name
    files = {}
    remaining = DOCUMENT_BYTES

    def visit(file):
        nonlocal remaining
        key = document_path(file.relative_to(target if folder else target.parent).as_posix())
        if file.is_symlink() or file.resolve() != file:
            raise ValueError("Document links forbidden")
        if file.is_dir():
            for child in file.iterdir():
                visit(child)
            return
        info = file.lstat()
        if not file.is_file() or info.st_nlink != 1:
            raise ValueError("Expected a regular file")
        if len(files) >= DOCUMENT_FILES or info.st_size > remaining:
            raise ValueError("Attachment exceeds limit")
        with file.open("rb") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())) or file.resolve() != file:
                raise ValueError("Document changed during collection")
            content = stream.read(remaining + 1)
        remaining -= len(content)
        if remaining < 0:
            raise ValueError("Attachment exceeds limit")
        files[key] = base64.b64encode(content).decode()

    if folder:
        for child in target.iterdir():
            visit(child)
    else:
        visit(target)
    if entry not in files:
        raise ValueError("Missing entrypoint")
    return files


def approval_snapshot(root):
    """Include ignored files as well as HEAD, without executing Git filters."""
    if root.is_symlink():
        raise ValueError("Invalid worktree")
    head = subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD", "--abbrev-ref", "HEAD"], timeout=30
    )
    snapshot = hashlib.sha256(head)

    def visit(path):
        snapshot.update(json.dumps([path.relative_to(root).as_posix(), path.lstat().st_mode]).encode())
        if path.is_symlink():
            snapshot.update(json.dumps(os.readlink(path)).encode())
        elif path.is_dir():
            for child in sorted(path.iterdir()):
                if child.name != ".git":
                    visit(child)
        elif path.is_file():
            with path.open("rb") as stream:
                checksum = hashlib.sha256()
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    checksum.update(block)
                snapshot.update(checksum.digest())
        else:
            raise ValueError("Unexpected special file in worktree")

    visit(root)
    return snapshot.hexdigest()


def main(data):
    op = data["op"]
    if op == "approval_snapshot":
        return approval_snapshot(ROOT)
    if op == "document":
        return document(ROOT, data["path"], data["entrypoint"])
    if op == "collect":
        sha = data["base_sha"]
        if len(sha) not in {40, 64} or any(c not in "0123456789abcdef" for c in sha):
            raise ValueError("Invalid base commit")
        with tempfile.TemporaryDirectory() as temp:
            env = dict(os.environ, GIT_INDEX_FILE=str(Path(temp) / "index"))

            def git(*args):
                result = subprocess.run(
                    [
                        "git",
                        "-c",
                        "core.hooksPath=/dev/null",
                        "-c",
                        "core.fsmonitor=false",
                        "-c",
                        "core.pager=cat",
                        "-C",
                        str(ROOT),
                        *args,
                    ],
                    env=env,
                    capture_output=True,
                    timeout=120,
                )
                if result.returncode:
                    raise ValueError("Cannot collect repository changes")
                return result.stdout

            git("read-tree", "HEAD")
            git("add", "--all", "--", ".")
            patch = git("diff", "--cached", "--binary", "--no-ext-diff", "--no-textconv", sha, "--")
            names = git("diff", "--cached", "--name-status", sha, "--").decode(errors="replace")
            bundle_path = Path(temp) / "changes.bundle"
            git("bundle", "create", str(bundle_path), "--all", "HEAD")
            bundle = bundle_path.read_bytes()
        if len(bundle) > 128 * 1024 * 1024 or len(patch) > 128 * 1024 * 1024:
            raise ValueError("Artifacts exceed limit")
        return {
            "patch": base64.b64encode(patch).decode(),
            "bundle": base64.b64encode(bundle).decode(),
            "files": names,
            "base_sha": sha,
            "patch_sha256": hashlib.sha256(patch).hexdigest(),
        }
    if op in {"read", "write"}:
        path = confined(data["path"], read=op == "read")
        if op == "read":
            if path.stat().st_size > LIMIT:
                raise ValueError("File exceeds 10 MiB")
            lines = path.read_text().splitlines(keepends=True)
            start = max(0, (data.get("line") or 1) - 1)
            end = start + data["limit"] if data.get("limit") is not None else None
            return {"content": "".join(lines[start:end])}
        content = data["content"]
        if len(content.encode()) > LIMIT:
            raise ValueError("File exceeds 10 MiB")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return {}
    TERMINALS.mkdir(mode=0o700, exist_ok=True)
    if op == "terminal_create":
        cwd = confined(data.get("cwd") or "/workspace")
        identifier = uuid.uuid4().hex
        prefix = TERMINALS / identifier
        # Wrapper and command share one process group, killed together.
        code = (
            "import subprocess,json,sys; p=subprocess.run(json.loads(sys.argv[1]),cwd=sys.argv[2]); "
            "open(sys.argv[3],'w').write(str(p.returncode))"
        )
        env = dict(os.environ)
        for item in data.get("env") or []:
            if "=" in item["name"] or "\0" in item["name"]:
                raise ValueError("Invalid environment name")
            env[item["name"]] = item["value"]
        with prefix.with_suffix(".log").open("wb") as output:
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    code,
                    json.dumps([data["command"], *(data.get("args") or [])]),
                    str(cwd),
                    str(prefix.with_suffix(".exit")),
                ],
                stdout=output,
                stderr=output,
                stdin=subprocess.DEVNULL,
                env=env,
                start_new_session=True,
            )
        prefix.with_suffix(".pid").write_text(str(proc.pid))
        return {"terminal_id": identifier}
    identifier = data["terminal_id"]
    if len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
        raise ValueError("Invalid terminal ID")
    prefix = TERMINALS / identifier
    if not prefix.with_suffix(".pid").exists():
        raise ValueError("Unknown terminal")
    if op in {"terminal_kill", "terminal_release"}:
        try:
            os.killpg(int(prefix.with_suffix(".pid").read_text()), signal.SIGKILL)
        except ProcessLookupError:
            pass
        prefix.with_suffix(".exit").write_text("137")
        if op == "terminal_release":
            for suffix in [".pid", ".log", ".exit"]:
                prefix.with_suffix(suffix).unlink(missing_ok=True)
        return {}
    if op == "terminal_output":
        limit = min(data.get("output_byte_limit") or LIMIT, LIMIT)
        with prefix.with_suffix(".log").open("rb") as stream:
            output = stream.read(limit + 1)
        status = prefix.with_suffix(".exit")
        return {
            "output": output[:limit].decode(errors="replace"),
            "truncated": len(output) > limit,
            "exit_status": {"exit_code": int(status.read_text())} if status.exists() else None,
        }
    raise ValueError("Unsupported operation")


if __name__ == "__main__":
    print(json.dumps(main(json.load(sys.stdin))))
