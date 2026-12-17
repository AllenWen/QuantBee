"""Shared HTTP/caching/rate-limit/failure-log helpers for QuantBee adapters."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import time
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class AdapterError(RuntimeError):
    pass


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def require_limit(parser: argparse.ArgumentParser) -> None:
    """``--limit`` is mandatory: bounded runs are the default, not an opt-in."""
    parser.add_argument(
        "--limit",
        type=int,
        required=True,
        help="必填：本次最多处理多少条外部项（防止误抓全市场数千条）",
    )


def cutoff_iso(as_of: str | None) -> str:
    if not as_of:
        return utcnow()
    text = as_of.strip()
    if len(text) == 10:
        return text + "T00:00:00Z"
    return text.replace("+00:00", "Z")


class FailureLog:
    """Append-only JSONL log of per-item failures (never silently drop errors)."""

    def __init__(self, path: Path):
        self.path = path

    def record(self, adapter: str, item: str, url: str, error: str, context: dict | None = None) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        row = {
            "at": utcnow(),
            "adapter": adapter,
            "item": item,
            "url": url,
            "error": error[:1000],
            "context": context or {},
        }
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


@dataclass
class RawResponse:
    url: str
    status: int
    body: bytes
    content_type: str
    retrieved_at: str
    content_sha256: str
    from_cache: bool
    cache_path: str
    effective_date: str | None = None

    def text(self, encoding: str | None = None) -> str:
        if encoding:
            return self.body.decode(encoding, errors="replace")
        for enc in ("utf-8", "utf-16", "gb18030"):
            try:
                return self.body.decode(enc)
            except Exception:
                continue
        return self.body.decode("utf-8", errors="replace")


class HttpClient:
    """curl-backed HTTP client with disk cache + per-host rate limiting.

    Using ``curl`` keeps behavior identical to the shell commands that were
    verified against the exchanges (``-4`` for SZSE IPv4, ``-k`` for its chain).
    """

    def __init__(
        self,
        *,
        root: Path,
        cache_dir: Path | None = None,
        failure_log: FailureLog | None = None,
        min_interval: float = 0.35,
        timeout: int = 45,
        refresh: bool = False,
    ):
        self.root = root
        self.cache_dir = cache_dir or (root / "data" / "local" / "raw")
        self.failure_log = failure_log or FailureLog(root / "data" / "local" / "logs" / "adapters_failures.jsonl")
        self.min_interval = min_interval
        self.timeout = timeout
        self.refresh = refresh
        self._last_call: dict[str, float] = {}

    # -- cache paths ---------------------------------------------------------
    def _cache_key(self, method: str, url: str, body: str | bytes | None) -> str:
        h = hashlib.sha256()
        h.update(method.encode())
        h.update(b"\n")
        h.update(url.encode())
        if body:
            h.update(b"\n")
            h.update(body if isinstance(body, bytes) else body.encode())
        return h.hexdigest()[:24]

    def _host_slug(self, url: str) -> str:
        host = urllib.parse.urlparse(url).netloc or "unknown"
        return host.replace(":", "_").replace("/", "_")

    def _paths(self, method: str, url: str, body: str | bytes | None) -> tuple[Path, Path]:
        key = self._cache_key(method, url, body)
        base = self.cache_dir / self._host_slug(url)
        return base / f"{key}.body", base / f"{key}.meta.json"

    # -- public --------------------------------------------------------------
    def get(
        self,
        url: str,
        *,
        adapter: str = "adapter",
        item: str = "",
        referer: str | None = None,
        ipv4_insecure: bool = False,
        headers: dict[str, str] | None = None,
        encoding: str | None = None,
        effective_date: str | None = None,
    ) -> RawResponse:
        return self.request(
            "GET", url, adapter=adapter, item=item, referer=referer,
            ipv4_insecure=ipv4_insecure, headers=headers, encoding=encoding,
            effective_date=effective_date,
        )

    def post(
        self,
        url: str,
        data: dict[str, Any] | str | bytes,
        *,
        adapter: str = "adapter",
        item: str = "",
        referer: str | None = None,
        headers: dict[str, str] | None = None,
        encoding: str | None = None,
        effective_date: str | None = None,
    ) -> RawResponse:
        if isinstance(data, dict):
            body: str | bytes = urllib.parse.urlencode(data)
        else:
            body = data
        return self.request(
            "POST", url, body=body, adapter=adapter, item=item, referer=referer,
            headers=headers, encoding=encoding, effective_date=effective_date,
        )

    def request(
        self,
        method: str,
        url: str,
        *,
        body: str | bytes | None = None,
        adapter: str = "adapter",
        item: str = "",
        referer: str | None = None,
        ipv4_insecure: bool = False,
        headers: dict[str, str] | None = None,
        encoding: str | None = None,
        effective_date: str | None = None,
        retries: int = 2,
    ) -> RawResponse:
        method = method.upper()
        body_path, meta_path = self._paths(method, url, body)
        if not self.refresh and body_path.exists() and meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                blob = body_path.read_bytes()
                return RawResponse(
                    url=url, status=int(meta.get("status", 200)), body=blob,
                    content_type=str(meta.get("content_type") or ""),
                    retrieved_at=str(meta.get("retrieved_at") or utcnow()),
                    content_sha256=str(meta.get("content_sha256") or hashlib.sha256(blob).hexdigest()),
                    from_cache=True, cache_path=str(body_path),
                    effective_date=meta.get("effective_date") or effective_date,
                )
            except Exception:
                pass  # corrupt cache -> re-fetch

        host = urllib.parse.urlparse(url).netloc
        wait = self.min_interval - (time.time() - self._last_call.get(host, 0.0))
        if wait > 0:
            time.sleep(wait)

        last_error: Exception | None = None
        for attempt in range(retries + 1):
            cmd = ["curl", "-sS", "--compressed", "--max-time", str(self.timeout), "-A", "Mozilla/5.0 QuantBee-research/1.0"]
            if ipv4_insecure:
                cmd += ["-4", "-k"]
            if referer:
                cmd += ["-H", f"Referer: {referer}"]
            for k, v in (headers or {}).items():
                cmd += ["-H", f"{k}: {v}"]
            if method == "POST":
                cmd += ["-X", "POST", "--data-binary", body if isinstance(body, str) else (body or b"").decode("utf-8", errors="replace")]
            cmd += [url]
            try:
                self._last_call[host] = time.time()
                proc = subprocess.run(cmd, capture_output=True, timeout=self.timeout + 10)
                if proc.returncode != 0:
                    raise AdapterError(f"curl exit {proc.returncode}: {proc.stderr.decode('utf-8', 'replace')[:300]}")
                blob = proc.stdout
                ctype = ""
                # curl --compressed handles gzip; content type is not exposed without -i.
                resp = RawResponse(
                    url=url,
                    status=200,
                    body=blob,
                    content_type=ctype,
                    retrieved_at=utcnow(),
                    content_sha256=hashlib.sha256(blob).hexdigest(),
                    from_cache=False,
                    cache_path=str(body_path),
                    effective_date=effective_date,
                )
                if not blob:
                    raise AdapterError("empty response body")
                body_path.parent.mkdir(parents=True, exist_ok=True)
                body_path.write_bytes(blob)
                meta = {
                    "url": url, "method": method, "status": 200, "content_type": ctype,
                    "retrieved_at": resp.retrieved_at, "content_sha256": resp.content_sha256,
                    "effective_date": effective_date, "bytes": len(blob),
                }
                meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
                return resp
            except Exception as exc:  # noqa: BLE001 - retry then log
                last_error = exc
                if attempt < retries:
                    time.sleep(0.8 * (attempt + 1))
        self.failure_log.record(adapter, item or url, url, f"{type(last_error).__name__}: {last_error}")
        raise AdapterError(f"HTTP failed for {url}: {last_error}")

    def fetch_bytes(self, url: str, *, adapter: str, item: str = "", referer: str | None = None, ipv4_insecure: bool = False, suffix: str = ".pdf") -> Path:
        """Ensure a binary document exists in the raw cache and return its path.

        The response body cache file has no extension; we expose a sibling
        symlink-like copy with the correct suffix for readability/tools.
        """
        resp = self.get(url, adapter=adapter, item=item, referer=referer, ipv4_insecure=ipv4_insecure)
        path = Path(resp.cache_path).with_suffix(suffix)
        if not path.exists() or path.stat().st_size != len(resp.body):
            path.write_bytes(resp.body)
        return path


def write_json_if_changed(path: Path, data: Any) -> bool:
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return True
