"""JSON-in / JSON-out CLI: ``python -m tools.math_kit <epv|dcf|metrics|valuation> --input file``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .metrics import operating_metrics
from .valuation import compute_valuation, reverse_valuation


def _read(path: str | None) -> dict:
    if path in (None, "-"):
        return json.load(sys.stdin)
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QuantBee math kit (JSON in / JSON out)")
    parser.add_argument("command", choices=["epv", "dcf", "valuation", "metrics", "reverse"])
    parser.add_argument("--input", "-i", default="-", help="JSON input file, or - for stdin")
    parser.add_argument("--output", "-o", default="-", help="JSON output file (default stdout)")
    parser.add_argument("--industry-class", default=None)
    parser.add_argument("--target-price", type=float, default=None)
    args = parser.parse_args(argv)

    payload = _read(args.input)
    if args.command == "metrics":
        result = operating_metrics(payload)
    elif args.command == "valuation":
        result = compute_valuation(payload, args.industry_class)
    elif args.command == "reverse":
        result = reverse_valuation(payload, args.target_price if args.target_price is not None else float(payload.get("target_price", 0)), args.industry_class)
    else:
        if not isinstance(payload, dict):
            raise SystemExit("model input must be a JSON object")
        payload = dict(payload)
        payload.setdefault("model_type", args.command)
        result = compute_valuation(payload, args.industry_class)

    text = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output in (None, "-"):
        print(text)
    else:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
