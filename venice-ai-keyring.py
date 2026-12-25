#!/usr/bin/env python3
"""Manage the shared, password-protected Venice API key from a desktop session."""

import argparse
import getpass
import sys

from modules.venice_credentials import (
    CredentialError, credential_source, delete_keyring_api_key, keyring_is_locked, lock_keyring,
    migrate_environment_api_key, set_credential_source, store_keyring_api_key, unlock_keyring,
)


def main(argv=None):
    """Open the graphical keyring manager or run a non-disclosing management command."""
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        from modules.keyring_gui import main as gui_main
        return gui_main()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    store = commands.add_parser("store", help="Store or replace the API key and select keyring mode.")
    store.add_argument("--from-environment", action="store_true",
                       help="Import VENICE_API_KEY or a supported local credential file.")
    commands.add_parser("status", help="Show the credential source and keyring lock state.")
    commands.add_parser("unlock", help="Open the platform's credential unlock prompt.")
    commands.add_parser("lock", help="Lock the Venice keyring.")
    commands.add_parser("delete", help="Remove the stored API key and lock the keyring.")
    commands.add_parser("use-environment", help="Explicitly select environment and local file credentials.")
    args = parser.parse_args(argv)
    try:
        if args.command == "store":
            if args.from_environment:
                migrate_environment_api_key()
            else:
                if not sys.stdin.isatty():
                    raise CredentialError("Run store in an interactive terminal or use --from-environment.")
                key = getpass.getpass("Venice API key: ")
                store_keyring_api_key(key)
            print("Venice API key stored. Keyring mode selected and keyring locked.")
        elif args.command == "status":
            print(f"Credential source: {credential_source()}")
            print(f"Venice keyring: {'locked' if keyring_is_locked() else 'unlocked'}")
        elif args.command == "unlock":
            unlock_keyring()
            print("Venice keyring unlocked.")
        elif args.command == "lock":
            lock_keyring()
            print("Venice keyring locked.")
        elif args.command == "delete":
            delete_keyring_api_key()
            print("Stored Venice API key deleted. Keyring locked.")
        elif args.command == "use-environment":
            set_credential_source("environment")
            print("Environment credential mode selected.")
    except (CredentialError, OSError, EOFError, KeyboardInterrupt) as exc:
        print(str(exc) or "Credential operation canceled.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
