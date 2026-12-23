#!/usr/bin/env python3
"""Keep the GitHub or GitLab access token in the macOS keychain.

Usage:
    python3 token_store.py store  github|gitlab [--url URL]   # hidden prompt, or stdin
    python3 token_store.py check  github|gitlab [--url URL]   # prints the last 4 chars
    python3 token_store.py get    github|gitlab [--url URL]   # prints the token
    python3 token_store.py delete github|gitlab [--url URL]

``--url`` is the address of a self-hosted GitLab. Uses the standard library only.
"""

import argparse
import getpass
import sys

from lib import keychain


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=["store", "check", "get", "delete"])
    parser.add_argument("platform", choices=["github", "gitlab"])
    parser.add_argument("--url", help="Self-hosted GitLab address.")
    args = parser.parse_args(argv)

    if not keychain.available():
        print("The macOS keychain is not available on this system.", file=sys.stderr)
        return 1
    host = keychain.host_for(args.platform, args.url)

    if args.action == "store":
        if sys.stdin.isatty():
            token = getpass.getpass(f"Token for {host} (hidden): ")
        else:
            token = sys.stdin.readline()
        try:
            keychain.store(host, token.strip())
        except (ValueError, RuntimeError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print(f"Saved the token for {host} in the keychain.")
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
