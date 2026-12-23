#!/usr/bin/env python3
"""Save the GitHub or GitLab access token, in the macOS keychain or a settings file.

Usage:
    python3 token_store.py store  github|gitlab [--url URL]   # hidden prompt, or stdin
    python3 token_store.py check  github|gitlab [--url URL]   # prints the last 4 chars
    python3 token_store.py get    github|gitlab [--url URL]   # prints the token
    python3 token_store.py delete github|gitlab [--url URL]

``store --env-file .coding-productivity.env`` writes the token in that file
instead of the keychain, on any system. The token itself is never printed.
``--url`` is the address of a self-hosted GitLab. Uses the standard library only.
"""

import argparse
import getpass
import os
import sys
from pathlib import Path

from lib import keychain


def write_env(path: Path, platform: str, token: str) -> None:
    """Set the platform's token line in a settings file, readable by the owner only."""
    if not keychain.is_safe(token):
        raise ValueError("The token is empty or has unexpected characters.")
    key = f"{platform.upper()}_TOKEN"
    lines = path.read_text().splitlines() if path.exists() else []
    kept = [ln for ln in lines if ln.split("=", 1)[0].strip() != key]
    at = next((i for i, ln in enumerate(lines) if ln.split("=", 1)[0].strip() == key), len(kept))
    kept.insert(at, f"{key}={token}")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        os.fchmod(fh.fileno(), 0o600)
        fh.write("\n".join(kept) + "\n")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=["store", "check", "get", "delete"])
    parser.add_argument("platform", choices=["github", "gitlab"])
    parser.add_argument("--url", help="Self-hosted GitLab address.")
    parser.add_argument("--env-file", type=Path,
                        help="With store: write the token in this file, not the keychain.")
    args = parser.parse_args(argv)
    if args.env_file and args.action != "store":
        parser.error("--env-file only goes with store")

    if not args.env_file and not keychain.available():
        print("The macOS keychain is not available on this system.", file=sys.stderr)
        return 1
    host = keychain.host_for(args.platform, args.url)

    if args.action == "store":
        if sys.stdin.isatty():
            token = getpass.getpass(f"Token for {host} (hidden): ")
        else:
            token = sys.stdin.readline()
        try:
            if args.env_file:
                write_env(args.env_file, args.platform, token.strip())
            else:
                keychain.store(host, token.strip())
        except (ValueError, RuntimeError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print(f"Saved the token for {host} in {args.env_file or 'the keychain'}.")
        return 0

    if args.action == "delete":
        found = keychain.delete(host)
        print(f"Removed the token for {host}." if found else f"No token stored for {host}.")
        return 0 if found else 1

    token = keychain.get(host)
    if not token:
        print(f"No token stored for {host}.", file=sys.stderr)
        return 1
    print(token if args.action == "get" else f"Token for {host}: ****{token[-4:]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
