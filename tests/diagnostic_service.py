"""Explicit Doctor smoke test; requires a disposable XDG_CACHE_HOME input."""

import json
import os
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from subactor_search.__main__ import make_server
from subactor_search.indexer import index_fleet
from subactor_search.storage import default_db


def test_configured_service_http(tmp_path, monkeypatch):
    cache_value = os.environ.get("XDG_CACHE_HOME", "")
    assert cache_value, "diagnostic cache configuration is required"
    cache = Path(cache_value)
    assert cache.is_absolute() and cache.is_dir(), "diagnostic cache must exist"
    assert default_db() == cache / "subactor-search" / "index.sqlite"

    # Never open an existing index, even if the caller supplied a reused root.
    with tempfile.TemporaryDirectory(prefix="search-doctor-", dir=cache) as private:
        monkeypatch.setenv("XDG_CACHE_HOME", private)
        db = default_db()
        assert db.is_relative_to(Path(private))
        fleet = tmp_path / "fleet"
        repo = fleet / "diagnostic" / "service"
        repo.mkdir(parents=True)
        (repo / "README.md").write_text("# Service\nprofilecanary evidence\n")
        index_fleet(db, fleet)
        server = make_server(db, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        opener = build_opener(ProxyHandler({}))
        origin = f"http://127.0.0.1:{server.server_port}"
        try:
            with opener.open(origin + "/health", timeout=5) as response:
                assert response.status == 200
                assert json.load(response)["projects"] == 1
            query = urlencode({"q": "project:diagnostic/service text:profilecanary"})
            with opener.open(origin + "/search?" + query, timeout=5) as response:
                answer = json.load(response)
                assert answer["status"] == "ok"
                assert answer["evidence"][0]["project"] == "diagnostic/service"
                assert "profilecanary" in answer["evidence"][0]["excerpt"]
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
        assert not thread.is_alive()
    assert not Path(private).exists()
