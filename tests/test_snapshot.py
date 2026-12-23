"""The hosted snapshot must stay inside Cloudflare's free limits however many papers there are."""
from __future__ import annotations

import gzip
import json
from datetime import date

from chimera import siteexport, snapshot


def _add(core, n, start=0, status="indexed", title="Paper number {i} about retrieval", score=None):
    for i in range(start, start + n):
        core.db.upsert_paper({"id": f"arxiv-{i:07d}", "title": title.format(i=i), "abstract": f"Abstract {i}. " * 20,
                              "authors": ["Ada Lovelace"], "published_at": "2001-01-01", "status": status})
        if score is not None:
            core.db.conn.execute("UPDATE papers SET breakthrough_score=?, status=? WHERE id=?", (score, status, f"arxiv-{i:07d}"))


def _gz(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def _files(root):
    return [p for p in root.rglob("*") if p.is_file()]


def _record(out, slug):
    n = json.loads((out / "shards.json").read_text())["papers"]
    return _gz(out / "p" / f"{snapshot.fnv1a(slug) % n}.json.gz")[slug]


def _search(out, word):
    m = json.loads((out / "shards.json").read_text())["search"]
    shard = _gz(out / "s" / f"{snapshot.fnv1a(word[:3]) % m}.json.gz")
    return [shard["p"][i][0] for i in shard["t"].get(word, [])]


def test_hash_matches_the_browser():
    # the same vectors are asserted in web/lib/shards.test.ts
    assert snapshot.fnv1a("") == 2166136261
    assert snapshot.fnv1a("chimera") == 671984394
    assert snapshot.fnv1a("é中") == 1015332088


def test_every_paper_is_readable_from_a_shard(core, tmp_path, monkeypatch):
    monkeypatch.setattr(snapshot, "TARGET_SHARD_BYTES", 4000)
    _add(core, 60)
    snapshot.write_static(core.db, core.cfg, tmp_path, paper_shards=8, search_shards=4)
    for i in (0, 17, 59):
        rec = _record(tmp_path, f"paper-number-{i}-about-retrieval")
        assert rec["paper"]["id"] == f"arxiv-{i:07d}"
        assert rec["paper"]["abstract"].startswith(f"Abstract {i}.")


def test_file_count_stops_growing_with_papers(core, tmp_path, monkeypatch):
    monkeypatch.setattr(snapshot, "TARGET_SHARD_BYTES", 2000)
    _add(core, 100)
    snapshot.write_static(core.db, core.cfg, tmp_path / "a", paper_shards=8, search_shards=4)
    _add(core, 900, start=100)
    snapshot.write_static(core.db, core.cfg, tmp_path / "b", paper_shards=8, search_shards=4)
    assert len(_files(tmp_path / "b")) <= len(_files(tmp_path / "a")) <= 8 + 4 + 10


def test_search_keeps_the_best_papers_for_a_common_word(core, tmp_path, monkeypatch):
    monkeypatch.setattr(snapshot, "POSTINGS_PER_WORD", 5)
    _add(core, 30)
    _add(core, 1, start=500, status="analyzed", title="Ternary retrieval", score=9.0)
    snapshot.write_static(core.db, core.cfg, tmp_path, paper_shards=4, search_shards=4)
    hits = _search(tmp_path, "retrieval")
    assert len(hits) == 5 and hits[0] == "ternary-retrieval"
    assert _search(tmp_path, "ternary") == ["ternary-retrieval"]


def test_oversized_search_shard_is_trimmed(core, tmp_path, monkeypatch):
    _add(core, 200)
    monkeypatch.setattr(snapshot, "MAX_FILE_BYTES", 1500)
    monkeypatch.setattr(snapshot, "TARGET_SHARD_BYTES", 1)
    snapshot.write_search(core.db, tmp_path, 2, lambda r: r["id"])
    assert all(p.stat().st_size <= 1500 for p in (tmp_path / "s").iterdir())


def test_catalog_is_capped(core, tmp_path, monkeypatch):
    monkeypatch.setattr(snapshot, "CATALOG_LIMIT", 10)
    for i in range(40):
        core.db.upsert_paper({"id": f"arxiv-{i}", "title": f"Fresh {i}", "published_at": date.today().isoformat(), "status": "indexed"})
    _add(core, 3, start=900, status="analyzed", title="Deep {i}", score=8.0)
    snapshot.write_static(core.db, core.cfg, tmp_path, paper_shards=4, search_shards=4)
    got = [p["slug"] for p in json.loads((tmp_path / "catalog.json").read_text())["papers"]]
    assert len(got) == 10 and {"deep-900", "deep-901", "deep-902"} <= set(got)


def test_stale_files_from_an_earlier_export_are_removed(core, tmp_path):
    (tmp_path / "papers" / "old").mkdir(parents=True)
    (tmp_path / "papers" / "old" / "summary.json").write_text("{}")
    (tmp_path / "search-index.json").write_text("{}")
    snapshot.write_static(core.db, core.cfg, tmp_path, paper_shards=4, search_shards=4)
    assert not (tmp_path / "papers").exists() and not (tmp_path / "search-index.json").exists()


def test_shard_budget_follows_profile_sizes():
    plan = snapshot.shard_budget({"big": 26000, "small": 50, "mid": 2000})
    assert plan["big"][0] > plan["mid"][0] > plan["small"][0] >= 1
    assert sum(p + s for p, s in plan.values()) + 3 * snapshot.APP_FILES_PER_PROFILE <= snapshot.MAX_FILES


def test_check_site_reports_both_limits(tmp_path, monkeypatch):
    for i in range(3):
        (tmp_path / f"f{i}").write_bytes(b"x" * 10)
    assert snapshot.check_site(tmp_path) == []
    monkeypatch.setattr(snapshot, "MAX_FILES", 2)
    monkeypatch.setattr(snapshot, "MAX_FILE_BYTES", 5)
    problems = " ".join(snapshot.check_site(tmp_path))
    assert "3 files" in problems and "f0" in problems
