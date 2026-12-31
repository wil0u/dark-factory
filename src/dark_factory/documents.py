"""Immutable step attachments, stored separately from refreshable Git exports."""

import asyncio
import base64
import hashlib
import io
import json
import re
import uuid
import zipfile
from pathlib import Path

from .domain import FactoryError
from .runtime.container_ops import DOCUMENT_BYTES, DOCUMENT_FILES, document, document_path


def verify(files, entry, secrets=()):
    if entry not in files or len(files) > DOCUMENT_FILES:
        raise ValueError("Invalid manifest")
    remaining = DOCUMENT_BYTES
    for key, encoded in files.items():
        document_path(key)
        content = base64.b64decode(encoded, validate=True)
        remaining -= len(content)
        if remaining < 0 or any(value and (value.encode() in content or value in key) for value in secrets):
            raise ValueError("Attachment too large or sensitive")


async def collect(backend, name, directory, spec, secrets):
    entry = spec.entrypoint or Path(spec.path).name
    if hasattr(backend, "workspace_path"):
        files = await asyncio.to_thread(
            document, Path(backend.workspace_path(name)), spec.path, spec.entrypoint
        )
    else:
        files = await backend.file_or_terminal(
            name, dict(op="document", path=spec.path, entrypoint=spec.entrypoint)
        )
    verify(files, entry, secrets)
    data = json.dumps(files).encode()
    key = uuid.uuid4().hex
    root = directory / "documents"
    root.mkdir(exist_ok=True, mode=0o700)
    if root.is_symlink():
        raise ValueError("Invalid document directory")
    with (root / key).open("xb") as stream:
        stream.write(data)
    return dict(
        id=key, entrypoint=entry, sha256=hashlib.sha256(data).hexdigest(), folder=bool(spec.entrypoint)
    )


def read(store, run_id, key):
    if re.fullmatch("[a-f0-9]{32}", key) and store.get("runs", run_id):
        for step in store.steps(run_id):
            for item in step.get("artifacts", []):
                if item.get("id") != key:
                    continue
                path = store.directory / "documents" / key
                try:
                    if (
                        path.is_symlink()
                        or path.parent.is_symlink()
                        or not path.is_file()
                        or path.stat().st_size > 2 * DOCUMENT_BYTES
                    ):
                        raise ValueError()
                    data = path.read_bytes()
                    if hashlib.sha256(data).hexdigest() != item["sha256"]:
                        raise ValueError()
                    files = json.loads(data)
                    verify(files, item["entrypoint"])
                    return item, files
                except (ValueError, OSError):
                    break
    raise FactoryError("document_not_found", "Document unavailable")


def download(item, files):
    if not item["folder"]:
        return item["entrypoint"], base64.b64decode(files[item["entrypoint"]])
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for path, data in files.items():
            archive.writestr(path, base64.b64decode(data))
    return "report.zip", output.getvalue()
