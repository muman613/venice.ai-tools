"""Record Venice inference usage in one portable database per project folder."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from time import monotonic

import requests

from modules.venice_pricing import image_unit_price, model_pricing, usd_amount

DATABASE = "metadata/venice-budget.sqlite3"


@dataclass(frozen=True)
class Usage:
    """One accepted inference request with optional token counts and currency amounts."""

    timestamp: str
    application: str
    endpoint: str
    model: str
    request_id: str | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    usd: Decimal | None
    diem: Decimal | None
    estimated: bool


@dataclass(frozen=True)
class BudgetSummary:
    """Totals with separate reported and estimated amounts and counts of missing data."""

    requests: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    reported_usd: Decimal
    estimated_usd: Decimal
    diem: Decimal
    unpriced: int


def _amount(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    return amount if amount.is_finite() and amount >= 0 else None


def _tokens(value):
    return value if type(value) is int and 0 <= value < 2**63 else None


def _usage(application, endpoint, model, response, data, estimate):
    headers = getattr(response, "headers", {})
    headers = {key.lower(): value for key, value in headers.items()} if isinstance(headers, Mapping) else {}
    data = data if isinstance(data, dict) else {}
    usage = data.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    cost = data.get("cost", usage.get("cost"))
    cost = cost if isinstance(cost, dict) else {}
    usd = _amount(cost.get("usd"))
    diem = _amount(cost.get("diem"))
    estimated = False
    if usd is None and diem is None:
        usd = _amount(estimate)
        estimated = usd is not None
    input_tokens = _tokens(usage.get("prompt_tokens", usage.get("input_tokens")))
    output_tokens = _tokens(usage.get("completion_tokens", usage.get("output_tokens")))
    total = _tokens(usage.get("total_tokens"))
    if total is None and input_tokens is not None and output_tokens is not None:
        total = _tokens(input_tokens + output_tokens)
    request_id = (headers.get("x-inference-request-id") or data.get("inference_request_id")
                  or data.get("queue_id") or data.get("id") or headers.get("x-request-id"))
    return Usage(datetime.now(timezone.utc).isoformat(timespec="seconds"), application, endpoint, model,
                 request_id if isinstance(request_id, str) and request_id else None,
                 input_tokens, output_tokens, total, usd, diem, estimated)


def _write(root, entry):
    database = Path(root) / DATABASE
    database.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(database, timeout=10)) as connection, connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS requests (
            timestamp TEXT NOT NULL, application TEXT NOT NULL, endpoint TEXT NOT NULL,
            model TEXT NOT NULL, request_id TEXT UNIQUE, input_tokens INTEGER,
            output_tokens INTEGER, total_tokens INTEGER, usd TEXT, diem TEXT, estimated INTEGER NOT NULL
        )""")
        connection.execute("""INSERT INTO requests VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(request_id) DO NOTHING""",
            (entry.timestamp, entry.application, entry.endpoint, entry.model, entry.request_id,
             entry.input_tokens, entry.output_tokens, entry.total_tokens,
             str(entry.usd) if entry.usd is not None else None,
             str(entry.diem) if entry.diem is not None else None, entry.estimated))


def read_budget(root):
    """Read a project's request history, newest first, without creating a database."""
    database = Path(root) / DATABASE
    if not database.is_file():
        return []
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        return [Usage(*row[:8], _amount(row[8]), _amount(row[9]), bool(row[10]))
                for row in connection.execute("SELECT * FROM requests ORDER BY rowid DESC")]


def summarize(entries):
    """Aggregate recorded requests without adding a token subtotal twice."""
    entries = list(entries)
    return BudgetSummary(
        len(entries), sum(row.input_tokens or 0 for row in entries),
        sum(row.output_tokens or 0 for row in entries), sum(row.total_tokens or 0 for row in entries),
        sum((row.usd for row in entries if not row.estimated and row.usd is not None), Decimal(0)),
        sum((row.usd for row in entries if row.estimated), Decimal(0)),
        sum((row.diem for row in entries if row.diem is not None), Decimal(0)),
        sum(row.usd is None and row.diem is None for row in entries),
    )


@lru_cache(maxsize=8)
def _catalog(kind, interval):
    # The public catalog supplies prices for jobs launched with only a saved model ID.
    try:
        response = requests.get("https://api.venice.ai/api/v1/models", params={"type": kind}, timeout=5)
        response.raise_for_status()
        models = response.json()["data"]
        if isinstance(models, dict):
            models = models.values()
        return {model["id"]: model for model in models}
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _price(kind, model, pricing):
    if pricing:
        return pricing
    return model_pricing(_catalog(kind, int(monotonic() // 300)).get(model)) or {}


def _image_estimate(endpoint, model, payload, pricing, reference_count):
    editing = endpoint != "image/generate"
    prices = _price("inpaint" if editing else "image", model, pricing)
    if editing and not payload.get("resolution") and prices.get("inpaint"):
        unit = usd_amount(prices.get("inpaint"))
    else:
        unit, _ = image_unit_price(prices, payload)
    if unit is None:
        return None
    total = Decimal(str(unit)) * int(payload.get("variants", 1))
    inputs = prices.get("inputImages") or {}
    if editing and inputs:
        count = reference_count or len(payload.get("images", ())) or 1
        extra = usd_amount(inputs.get("additional"))
        if extra is not None:
            total += Decimal(str(extra)) * max(0, count - inputs.get("included", 0))
    return total


@dataclass(frozen=True)
class ProjectBudget:
    """Capture a project root and application before starting a background operation."""

    root: Path | None
    application: str

    def record(self, response, endpoint, model, *, data=None, estimate=None):
        """Record a successful inference response once, excluding all content and credentials."""
        if self.root is None:
            return
        try:
            entry = _usage(self.application, endpoint, model, response, data, estimate)
            _write(self.root, entry)
        except (OSError, sqlite3.Error) as exc:
            # A bookkeeping failure must never cause a second paid request.
            logging.getLogger(__name__).warning("Could not record Venice project usage: %s", exc)

    def image(self, response, endpoint, payload, pricing=None, *, data=None, reference_count=None):
        """Record an image request using the submitted variant count and pricing tier."""
        if self.root is None:
            return
        model = payload.get("model") or payload["modelId"]
        estimate = None
        if not isinstance(data, dict) or not data.get("cost"):
            try:
                estimate = _image_estimate(endpoint, model, payload, pricing, reference_count)
            except (ValueError, TypeError, AttributeError, InvalidOperation):
                pass
        self.record(response, endpoint, model, data=data, estimate=estimate)

    def speech(self, response, model, characters):
        """Record one speech chunk at the advertised rate per million input characters."""
        if self.root is None:
            return
        prices = _price("tts", model, None)
        rate = _amount(usd_amount(prices.get("input"))) if isinstance(prices, dict) else None
        estimate = rate * characters / 1_000_000 if rate is not None else None
        self.record(response, "audio/speech", model, estimate=estimate)
