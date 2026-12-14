import os
import re

import keyring

from .domain import FactoryError


class Secrets:
    def resolve(self, reference: str) -> str:
        if reference.startswith("$"):
            value = os.environ.get(reference[1:], "")
        elif reference.startswith("keyring:"):
            value = keyring.get_password("dark-factory", reference.removeprefix("keyring:")) or ""
        else:
            raise FactoryError("invalid_secret_ref", "Use keyring:name or $ENV_NAME, never a literal token")
        if not value.strip():
            raise FactoryError("missing_secret", f"Secret reference is not configured: {reference}")
        return value

    def save(self, name: str, value: str):
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", name) or not value.strip():
            raise FactoryError("invalid_secret", "Secret name or value is invalid")
        keyring.set_password("dark-factory", name, value)

    def exists(self, name: str) -> bool:
        """Whether a vault entry holds a value; the value itself is never returned."""
        return bool((keyring.get_password("dark-factory", name) or "").strip())

    def redact(self, text: str, values: list[str]) -> str:
        for value in values:
            if value:
                text = text.replace(value, "[REDACTED]")
        return text
