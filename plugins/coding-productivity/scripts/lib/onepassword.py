"""
Access tokens kept in 1Password.

A token setting may hold a secret reference (``op://vault/item/field``)
instead of the token. The 1Password command-line tool, ``op``, reads it when a
script needs the token; the token itself is never written to disk.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess

_PART = r"[A-Za-z0-9 ._-]+"
_REFERENCE = re.compile(rf"op://{_PART}/{_PART}(/{_PART}){{1,2}}(\?[A-Za-z0-9=&_-]+)?")
_TIMEOUT = 120  # seconds; leaves time to approve the Touch ID prompt


class OnePasswordError(RuntimeError):
    """The token could not be read from 1Password. The message says why."""


def is_reference(value: str | None) -> bool:
    """True for anything meant as a reference, well formed or not."""
    return bool(value) and value.strip().lower().startswith("op://")


def is_valid(reference: str) -> bool:
    return bool(_REFERENCE.fullmatch(reference.strip()))


def read(reference: str, account: str | None = None) -> str:
    """The secret behind *reference*. Raises ``OnePasswordError``."""
    reference = reference.strip()
    if not is_valid(reference):
        raise OnePasswordError(
            "The 1Password reference must look like op://vault/item/field. For a "
            "name with other characters, use its ID."
        )
    op = shutil.which("op")
    if not op:
        raise OnePasswordError(
            "The token is a 1Password reference, but the 1Password command-line "
            "tool (op) is not installed or not on PATH."
        )
    argv = [op, "read", "--no-newline", reference]
    # A service account belongs to one account already.
    if account and not os.environ.get("OP_SERVICE_ACCOUNT_TOKEN"):
        argv += ["--account", account]
    try:
        result = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, timeout=_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise OnePasswordError(
            f"1Password did not answer in {_TIMEOUT} seconds. An unattended run "
            "cannot approve the prompt: it needs a service account "
            "(OP_SERVICE_ACCOUNT_TOKEN)."
        ) from None
    except OSError as exc:
        raise OnePasswordError(f"Could not run op: {exc}") from None
    if result.returncode != 0:
        detail = (result.stderr.strip().splitlines() or [f"exit {result.returncode}"])[-1]
        raise OnePasswordError(f"1Password could not read the token: {detail}")
    token = result.stdout.strip()
    if not token:
        raise OnePasswordError("The 1Password field is empty.")
    return token
