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


def confined(value):
    path = Path(value)
    if not path.is_absolute():
        raise ValueError("ACP paths must be absolute")
    resolved = path.resolve()
    if not resolved.is_relative_to(ROOT.resolve()):
        raise ValueError("Path is outside this workspace")
    return resolved


def main(data):
    op = data["op"]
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
        path = confined(data["path"])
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
