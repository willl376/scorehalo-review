import json

from scorehalo.serve import _message_item, render_index


def test_short_message_is_plain_item():
    assert _message_item("short") == "<li>short</li>"


def test_long_message_collapses():
    out = _message_item("x" * 500)
    assert "<details>" in out and out.count("x") >= 500


def _outdir(tmp_path):
    report = {"joined_normalize": [
        {"code": "voice_long", "part": "P2", "measure": "23", "staff": "1", "voice": "1", "detail": "6 unit(s) too long; forward gaps ..."},
        {"code": "voice_long", "part": "P2", "measure": "23", "staff": "1", "voice": "2",
         "detail": "6 unit(s) too long; forward gaps ...; suggested: shrink the leading forward (run with --repair-gaps)"},
    ]}
    (tmp_path / "verification.json").write_text(json.dumps(report), encoding="utf-8")
    manifest = {"verification_report": "verification.json",
                "dropped_bars": [{"page": 2, "bar": 7, "reason": "x"}],
                "pages": [{"index": 1, "source_page": 24, "ok": True, "measures": 30, "musicxml_path": "p.musicxml"}]}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return tmp_path


def test_timing_grouped_one_line_per_bar(tmp_path):
    page = render_index(_outdir(tmp_path))
    assert page.count("joined bar 23") == 1
    assert "Joined score timing, by bar (1)" in page
    assert "(--repair-gaps suggested)" in page


def test_bars_removed_count_excludes_the_note(tmp_path):
    page = render_index(_outdir(tmp_path))
    assert "Bars removed (1)" in page and "Note: per-page findings" in page
