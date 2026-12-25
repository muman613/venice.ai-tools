"""List the Venice Wan 2.7 models using the selected Venice API credential source."""

import json
import sys

import requests

from modules.venice_credentials import CredentialError, require_venice_api_key


def main():
    """Retrieve and print matching model metadata without displaying credentials."""
    try:
        api_key = require_venice_api_key()
    except CredentialError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    response = requests.get(
        "https://api.venice.ai/api/v1/models",
        headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
        timeout=60,
    )
    response.raise_for_status()
    data = response.json()
    models = data.get("data", data)
    if isinstance(models, dict):
        models = list(models.values())
    for model in models:
        text = json.dumps(model, ensure_ascii=False).lower()
        if "wan" in text and any(version in text for version in ("2.7", "2-7", "2_7", "wan27")):
            print(json.dumps(model, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
