import json

from scorehalo.serve import render_index


def _outdir(tmp_path, report, manifest_extra=None):
    (tmp_path / "verification.json").write_text(json.dumps(report), encoding="utf-8")
    manifest = {
        "engine": "homr", "verification_report": "verification.json",
        "pages": [
            {"index": 1, "source": "a.pdf", "source_page": 24, "ok": True, "measures": 12, "musicxml_path": "pages/p.musicxml"},
            {"index": 2, "source": "a.pdf", "source_page": 25, "ok": True, "measures": 12, "musicxml_path": "pages/p.musicxml"},
        ],
    }
    manifest.update(manifest_extra or {})
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return tmp_path


def test_panel_lists_dropped_bars_and_maps_joined_bars_to_pages(tmp_path):
    outdir = _outdir(tmp_path, {"joined_normalize": [
        {"code": "voice_long", "part": "P2", "measure": "23", "staff": "1", "voice": "2", "detail": "6 units too long"}]},
        {"dropped_bars": [{"page": 2, "bar": 7, "reason": "x"}]})
    page = render_index(outdir)
    assert "Needs review" in page
    assert "page 2, bar 7: removed" in page
    assert "page 2 (PDF p.25), bar 11 on that page" in page
    assert "voice_long" in page and "6 units too long" in page


def test_no_panel_when_nothing_to_review(tmp_path):
    outdir = _outdir(tmp_path, {"joined_normalize": [], "layout": []})
    assert "Needs review" not in render_index(outdir)


def test_missing_report_is_tolerated(tmp_path):
    outdir = _outdir(tmp_path, {})
    (tmp_path / "verification.json").unlink()
    assert "ScoreHalo review" in render_index(outdir)
