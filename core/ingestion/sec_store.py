import hashlib
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.ingestion.sec_client import SECClient

logger = logging.getLogger(__name__)

STORE_DIR = Path("cache/sec_store")
DEFAULT_TTL_HOURS = 24.0
MODES = ("live", "snapshot")


class SnapshotError(RuntimeError):
    pass


class StaleDataError(RuntimeError):
    pass


class CachedSECClient(SECClient):
    def __init__(self, user_agent=None, transport=None, mode=None, ttl_hours=None, snapshot_id=None, root=None, now=None, allow_stale=False):
        self.mode = (mode or os.environ.get("SEC_CACHE_MODE") or "live").lower()
        if self.mode not in MODES:
            raise ValueError(f"SEC cache mode must be one of {MODES}, not {self.mode!r}")
        self.snapshot_id = snapshot_id or os.environ.get("SEC_SNAPSHOT_ID") or None
        if self.mode == "snapshot" and not self.snapshot_id:
            raise ValueError("snapshot mode needs a snapshot id (SEC_SNAPSHOT_ID)")
        agent = user_agent or os.environ.get("SEC_USER_AGENT") or ("snapshot-replay" if self.mode == "snapshot" else None)
        if agent is None:
            raise ValueError("SEC_USER_AGENT is required to fetch from the SEC")
        super().__init__(user_agent=agent, transport=transport)

        ttl = ttl_hours if ttl_hours is not None else os.environ.get("SEC_CACHE_TTL_HOURS")
        self.ttl = timedelta(hours=float(ttl) if ttl not in (None, "") else DEFAULT_TTL_HOURS)
        self.root = Path(root or os.environ.get("SEC_STORE_DIR") or STORE_DIR)
        self.allow_stale = allow_stale
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._session = {}
        self._manifest_cache = None

    def get(self, url, use_cache=True):
        return json.loads(self._body(url, "json", use_cache))

    def get_text(self, url, use_cache=True):
        return self._body(url, "text", use_cache)

    def freeze(self, snapshot_id):
        path = self._snapshot_path(snapshot_id)
        if path.exists():
            raise SnapshotError(f"snapshot {snapshot_id!r} already exists; snapshots are never overwritten")
        manifest = {
            "snapshot_id": snapshot_id,
            "created_at": self._now().isoformat(),
            "sources": {
                url: {"sha256": record["sha256"], "fetched_at": record["fetched_at"], "kind": record["kind"]}
                for url, record in sorted(self._session.items())
            },
        }
        self._write(path, json.dumps(manifest, indent=2))
        logger.info("froze snapshot %s with %d sources", snapshot_id, len(manifest["sources"]))
        return path

    def session_records(self):
        return [dict(record) for _, record in sorted(self._session.items())]

    def data_version(self):
        return {
            "mode": self.mode,
            "snapshot_id": self.snapshot_id if self.mode == "snapshot" else None,
            "ttl_hours": self.ttl.total_seconds() / 3600,
            "sources": self.session_records(),
        }

    def _body(self, url, kind, use_cache):
        if self.mode == "snapshot":
            return self._from_snapshot(url, kind)
        return self._live(url, kind, use_cache)

    def _live(self, url, kind, use_cache):
        entry = self._read_entry(url)
        latest = entry["records"][-1] if entry["records"] else None

        if use_cache and latest is not None and self._fresh(latest):
            body = self._read_blob(latest["sha256"])
            if body is not None:
                self._note(url, latest, kind)
                return body

        try:
            response = self._request(url)
        except Exception as exc:
            if latest is None or not use_cache:
                raise
            stale = self._read_blob(latest["sha256"]) if self.allow_stale else None
            if stale is not None:
                logger.warning("using stale SEC data for %s because the refresh failed: %s", url, exc)
                self._note(url, latest, kind, stale=True)
                return stale
            raise StaleDataError(
                f"the saved copy of {url} is older than {self.ttl.total_seconds() / 3600:g} hours and refreshing it failed: {exc}"
            ) from exc

        body = response.text
        digest = _sha256(body)
        record = {"fetched_at": self._now().isoformat(), "sha256": digest, "kind": kind}
        if latest is not None and latest["sha256"] != digest:
            logger.info("SEC content changed for %s", url)
        self._write(self._blob_path(digest), body)
        entry["url"] = url
        entry["records"].append(record)
        self._write(self._entry_path(url), json.dumps(entry))
        self._note(url, record, kind)
        return body

    def _from_snapshot(self, url, kind):
        source = self._manifest()["sources"].get(url)
        if source is None:
            raise SnapshotError(f"{url} is not part of snapshot {self.snapshot_id!r}")
        body = self._read_blob(source["sha256"])
        if body is None or _sha256(body) != source["sha256"]:
            raise SnapshotError(f"the saved content for {url} is missing or does not match snapshot {self.snapshot_id!r}")
        self._note(url, source, kind)
        return body

    def _manifest(self):
        if self._manifest_cache is None:
            path = self._snapshot_path(self.snapshot_id)
            if not path.exists():
                raise SnapshotError(f"snapshot {self.snapshot_id!r} does not exist")
            self._manifest_cache = json.loads(path.read_text(encoding="utf-8"))
        return self._manifest_cache

    def _fresh(self, record):
        fetched = datetime.fromisoformat(record["fetched_at"])
        return self._now() - fetched < self.ttl

    def _note(self, url, record, kind, stale=False):
        self._session[url] = {
            "url": url, "sha256": record["sha256"], "fetched_at": record["fetched_at"], "kind": kind, "stale": stale,
        }

    def _read_entry(self, url):
        path = self._entry_path(url)
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data.get("records"), list):
                    return data
            except (OSError, ValueError):
                logger.warning("ignoring a corrupt SEC cache entry for %s", url)
        return {"url": url, "records": []}

    def _read_blob(self, digest):
        path = self._blob_path(digest)
        return path.read_text(encoding="utf-8") if path.exists() else None

    def _entry_path(self, url):
        return self.root / "entries" / f"{_sha256(url)}.json"

    def _blob_path(self, digest):
        return self.root / "blobs" / f"{digest}.txt"

    def _snapshot_path(self, snapshot_id):
        return self.root / "snapshots" / f"{re.sub(r'[^A-Za-z0-9._-]+', '-', str(snapshot_id))}.json"

    @staticmethod
    def _write(path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(content, encoding="utf-8")
        os.replace(temporary, path)


def make_sec_client(**kwargs):
    return CachedSECClient(**kwargs)


def _sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
