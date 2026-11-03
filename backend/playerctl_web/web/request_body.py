"""Request body parsing shared by the Flask routes."""

from __future__ import annotations

from typing import Any

from flask import request


def json_object() -> dict[str, Any]:
    """Return the JSON request body if it is an object, else an empty dict.

    Malformed JSON, a non-JSON content type and JSON that is not an object
    all yield ``{}``, so handlers can call ``.get`` and answer 400 for missing
    fields instead of failing with 500.
    """
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}
