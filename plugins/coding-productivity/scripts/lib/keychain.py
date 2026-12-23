"""
Access tokens in the macOS login keychain.

One generic password item per server: service ``coding-productivity``,
account = host name (``github.com``, ``gitlab.example.com``). A token written
in ``.coding-productivity.env`` wins over the keychain; the keychain is read
when that setting is empty. On other systems every lookup returns None.

Set ``CODING_PRODUCTIVITY_NO_KEYCHAIN=1`` to skip the keychain entirely.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import warnings
from urllib.parse import urlsplit

SERVICE = "coding-productivity"
SECURITY = "/usr/bin/security"
_NOT_FOUND = 44  # errSecItemNotFound, as `security` reports it
# What `security -i` can take inside double quotes without any escaping.
_SAFE = re.compile(r"[A-Za-z0-9._~:+/=-]+")


def is_safe(value: str) -> bool:
    return bool(_SAFE.fullmatch(value))


def available() -> bool:
    if os.environ.get("CODING_PRODUCTIVITY_NO_KEYCHAIN"):
        return False
    return sys.platform == "darwin" and os.path.exists(SECURITY)


def host_for(platform: str, url: str | None = None) -> str:
    """The keychain account for a platform: the server's host name."""
    if platform == "github":
        return "github.com"
    if platform != "gitlab":
        raise ValueError(f"Unknown platform: {platform}")
    url = (url or "").strip() or "https://gitlab.com"
    parts = urlsplit(url if "//" in url else f"//{url}")
    return parts.netloc.rsplit("@", 1)[-1].lower()


def _run(args: list[str], stdin: str | None = None):
    try:
        return subprocess.run(
            [SECURITY, *args], input=stdin, capture_output=True, text=True,
            timeout=30,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        warnings.warn(f"Keychain call failed: {type(exc).__name__}", stacklevel=3)
        return None


def get(host: str) -> str | None:
    """The stored token for *host*, or None."""
    if not available():
        return None
    result = _run(["find-generic-password", "-s", SERVICE, "-a", host, "-w"])
    if result is None:
        return None
    if result.returncode != 0:
        if result.returncode != _NOT_FOUND:
            warnings.warn(
                f"Could not read the keychain item for {host} "
                f"(security exit {result.returncode}). Is the keychain locked?",
                stacklevel=2,
            )
        return None
    return result.stdout.strip() or None


def store(host: str, token: str) -> None:
    """Save *token* for *host*, replacing any earlier one.

    The command goes to ``security -i`` on stdin, so the token never shows up
    in the process list. Raises ``RuntimeError`` if it cannot be read back.
    """
    if not available():
        raise RuntimeError("The macOS keychain is not available on this system.")
    for name, value in (("host", host), ("token", token)):
        if not is_safe(value):
            raise ValueError(f"The {name} is empty or has unexpected characters.")
    _run(
        ["-i"],
        stdin=(f'add-generic-password -U -s "{SERVICE}" -a "{host}" '
               f'-l "{SERVICE} ({host})" -w "{token}"\n'),
    )
    if get(host) != token:
        raise RuntimeError(f"The token for {host} was not saved to the keychain.")


def delete(host: str) -> bool:
    """Remove the item for *host*. False when there was none."""
    if not available():
        return False
    result = _run(["delete-generic-password", "-s", SERVICE, "-a", host])
    return result is not None and result.returncode == 0
