"""Data adapters for QuantBee.

These adapters pull **raw public data** into ``data/local/raw`` (ignored by git),
normalize it into snapshots under ``data/universe/snapshots`` / ``data/market``,
and write a per-item failure log.  They never edit immutable research, evidence
or review records and never execute downloaded code.

Design rules (see docs/DESIGN_DECISIONS.md):
- ``--limit`` is mandatory on every adapter CLI: we never crawl thousands by accident.
- every HTTP call is cached by URL hash; ``--refresh`` re-fetches.
- every host gets at least ``--min-interval`` seconds between calls.
- every item that fails is appended to ``data/local/logs/adapters_failures.jsonl``.
- every output carries the source URL, retrieval time, content digest, effective
  date and a scope note ("scope by source & date").
"""

from .common import (  # noqa: F401
    AdapterError,
    FailureLog,
    HttpClient,
    RawResponse,
    cutoff_iso,
    require_limit,
)
