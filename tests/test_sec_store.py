import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from core.ingestion import sec_client
from core.ingestion.sec_store import CachedSECClient, SnapshotError, StaleDataError, make_sec_client

URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK0001108524.json"
TEXT_URL = "https://www.sec.gov/Archives/edgar/data/1108524/x/ex99.htm"


class Clock:
    def __init__(self):
        self.current = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.current

    def advance(self, hours):
        self.current += timedelta(hours=hours)


class Server:
    def __init__(self):
        self.bodies = {URL: json.dumps({"v": 1}), TEXT_URL: "<html>press release</html>"}
        self.calls = []
        self.down = False

    def __call__(self, request):
        self.calls.append(str(request.url))
        if self.down:
            raise httpx.ConnectError("network down")
        return httpx.Response(200, text=self.bodies[str(request.url)])


@pytest.fixture(autouse=True)
def isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(sec_client, "CACHE_DIR", tmp_path / "legacy")
    monkeypatch.setattr(sec_client, "MIN_INTERVAL", 0)
    for name in ("SEC_CACHE_MODE", "SEC_CACHE_TTL_HOURS", "SEC_SNAPSHOT_ID", "SEC_STORE_DIR"):
        monkeypatch.delenv(name, raising=False)


def make(tmp_path, server, clock, **kwargs):
    kwargs.setdefault("mode", "live")
    return CachedSECClient(user_agent="test agent", transport=httpx.MockTransport(server), root=tmp_path / "store", now=clock, **kwargs)


def test_a_fresh_copy_is_served_from_disk(tmp_path):
    server, clock = Server(), Clock()
    client = make(tmp_path, server, clock)

    assert client.get(URL) == {"v": 1}
    clock.advance(23)
    assert client.get(URL) == {"v": 1}

    assert len(server.calls) == 1


def test_a_copy_older_than_the_expiry_is_fetched_again(tmp_path):
    server, clock = Server(), Clock()
    client = make(tmp_path, server, clock, ttl_hours=24)
    client.get(URL)

    clock.advance(25)
    client.get(URL)

    assert len(server.calls) == 2


def test_the_expiry_can_be_set_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SEC_CACHE_TTL_HOURS", "1")
    server, clock = Server(), Clock()
    client = make(tmp_path, server, clock)
    client.get(URL)

    clock.advance(2)
    client.get(URL)

    assert len(server.calls) == 2


def test_a_zero_expiry_always_refreshes(tmp_path):
    server, clock = Server(), Clock()
    client = make(tmp_path, server, clock, ttl_hours=0)

    client.get(URL)
    client.get(URL)

    assert len(server.calls) == 2


def test_use_cache_false_forces_a_refresh(tmp_path):
    server, clock = Server(), Clock()
    client = make(tmp_path, server, clock)
    client.get(URL)

    client.get(URL, use_cache=False)

    assert len(server.calls) == 2


def test_changed_content_is_picked_up_on_refresh_and_the_old_version_is_kept(tmp_path):
    server, clock = Server(), Clock()
    client = make(tmp_path, server, clock)
    client.get(URL)
    server.bodies[URL] = json.dumps({"v": 2})
    clock.advance(25)

    assert client.get(URL) == {"v": 2}

    entry = json.loads(next((tmp_path / "store" / "entries").glob("*.json")).read_text(encoding="utf-8"))
    assert len(entry["records"]) == 2
    assert entry["records"][0]["sha256"] != entry["records"][1]["sha256"]
    assert len(list((tmp_path / "store" / "blobs").glob("*.txt"))) == 2


def test_unchanged_content_adds_a_fetch_record_but_no_new_blob(tmp_path):
    server, clock = Server(), Clock()
    client = make(tmp_path, server, clock)
    client.get(URL)
    clock.advance(25)
    client.get(URL)

    assert len(list((tmp_path / "store" / "blobs").glob("*.txt"))) == 1


def test_each_fetch_records_the_url_hash_time_and_kind(tmp_path):
    server, clock = Server(), Clock()
    client = make(tmp_path, server, clock)
    client.get(URL)
    client.get_text(TEXT_URL)

    records = {r["url"]: r for r in client.session_records()}

    assert records[URL]["kind"] == "json" and records[TEXT_URL]["kind"] == "text"
    assert len(records[URL]["sha256"]) == 64
    assert records[URL]["fetched_at"] == "2026-12-01T12:00:00+00:00"


def test_a_failed_refresh_never_silently_serves_outdated_data(tmp_path):
    server, clock = Server(), Clock()
    client = make(tmp_path, server, clock)
    client.get(URL)
    server.down = True
    clock.advance(25)

    with pytest.raises(StaleDataError):
        client.get(URL)


def test_stale_data_is_used_only_when_explicitly_allowed_and_is_marked(tmp_path):
    server, clock = Server(), Clock()
    client = make(tmp_path, server, clock, allow_stale=True)
    client.get(URL)
    server.down = True
    clock.advance(25)

    assert client.get(URL) == {"v": 1}
    assert client.session_records()[0]["stale"] is True


def test_a_first_time_fetch_that_fails_raises_the_network_error(tmp_path):
    server, clock = Server(), Clock()
    server.down = True

    with pytest.raises(httpx.ConnectError):
        make(tmp_path, server, clock).get(URL)


def test_a_fresh_copy_is_used_even_while_the_network_is_down(tmp_path):
    server, clock = Server(), Clock()
    client = make(tmp_path, server, clock)
    client.get(URL)
    server.down = True

    assert client.get(URL) == {"v": 1}


def test_a_new_process_reuses_what_an_earlier_one_saved(tmp_path):
    server, clock = Server(), Clock()
    make(tmp_path, server, clock).get(URL)

    make(tmp_path, server, clock).get(URL)

    assert len(server.calls) == 1


def test_a_corrupt_cache_entry_is_ignored_and_refetched(tmp_path):
    server, clock = Server(), Clock()
    client = make(tmp_path, server, clock)
    client.get(URL)
    next((tmp_path / "store" / "entries").glob("*.json")).write_text("{broken", encoding="utf-8")

    assert make(tmp_path, server, clock).get(URL) == {"v": 1}
    assert len(server.calls) == 2


def test_a_snapshot_replays_exactly_the_data_that_was_used(tmp_path):
    server, clock = Server(), Clock()
    live = make(tmp_path, server, clock)
    live.get(URL)
    live.get_text(TEXT_URL)
    live.freeze("run-2026-12-01")
    server.bodies[URL] = json.dumps({"v": 99})
    clock.advance(24 * 30)
    calls_before = len(server.calls)

    replay = make(tmp_path, server, clock, mode="snapshot", snapshot_id="run-2026-12-01")

    assert replay.get(URL) == {"v": 1}
    assert replay.get_text(TEXT_URL) == "<html>press release</html>"
    assert len(server.calls) == calls_before


def test_a_snapshot_never_touches_the_network_even_for_a_url_it_lacks(tmp_path):
    server, clock = Server(), Clock()
    live = make(tmp_path, server, clock)
    live.get(URL)
    live.freeze("s1")
    calls_before = len(server.calls)
    replay = make(tmp_path, server, clock, mode="snapshot", snapshot_id="s1")

    with pytest.raises(SnapshotError):
        replay.get(TEXT_URL)

    assert len(server.calls) == calls_before


def test_a_snapshot_detects_content_that_no_longer_matches_its_hash(tmp_path):
    server, clock = Server(), Clock()
    live = make(tmp_path, server, clock)
    live.get(URL)
    live.freeze("s1")
    next((tmp_path / "store" / "blobs").glob("*.txt")).write_text('{"v": 2}', encoding="utf-8")

    with pytest.raises(SnapshotError):
        make(tmp_path, server, clock, mode="snapshot", snapshot_id="s1").get(URL)


def test_snapshots_are_immutable(tmp_path):
    server, clock = Server(), Clock()
    live = make(tmp_path, server, clock)
    live.get(URL)
    live.freeze("s1")

    with pytest.raises(SnapshotError):
        live.freeze("s1")


def test_a_missing_snapshot_is_an_error_not_a_silent_live_fetch(tmp_path):
    server, clock = Server(), Clock()

    with pytest.raises(SnapshotError):
        make(tmp_path, server, clock, mode="snapshot", snapshot_id="nope").get(URL)

    assert server.calls == []


def test_snapshot_mode_needs_an_id_and_no_user_agent(tmp_path):
    with pytest.raises(ValueError):
        CachedSECClient(mode="snapshot", root=tmp_path / "s")

    client = CachedSECClient(mode="snapshot", snapshot_id="x", root=tmp_path / "s")
    assert client.mode == "snapshot"


def test_live_mode_without_a_user_agent_is_refused(tmp_path, monkeypatch):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)

    with pytest.raises(ValueError):
        CachedSECClient(mode="live", root=tmp_path / "s")


def test_an_unknown_mode_is_refused(tmp_path):
    with pytest.raises(ValueError):
        CachedSECClient(user_agent="a", mode="offline", root=tmp_path / "s")


def test_the_data_version_names_the_mode_snapshot_and_sources(tmp_path):
    server, clock = Server(), Clock()
    live = make(tmp_path, server, clock)
    live.get(URL)
    live.freeze("s1")
    replay = make(tmp_path, server, clock, mode="snapshot", snapshot_id="s1")
    replay.get(URL)

    assert live.data_version()["mode"] == "live" and live.data_version()["snapshot_id"] is None
    version = replay.data_version()
    assert version["mode"] == "snapshot" and version["snapshot_id"] == "s1"
    assert [s["url"] for s in version["sources"]] == [URL]


def test_the_factory_reads_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "env agent")
    monkeypatch.setenv("SEC_STORE_DIR", str(tmp_path / "envstore"))
    monkeypatch.setenv("SEC_CACHE_TTL_HOURS", "6")

    client = make_sec_client()

    assert client.user_agent == "env agent" and client.root == tmp_path / "envstore"
    assert client.ttl == timedelta(hours=6)
