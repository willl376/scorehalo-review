from types import SimpleNamespace

from scorehalo.pipeline import _page_layout_findings


def _bar(n, key=None, rest=True):
    attrs = f"<attributes><key><fifths>{key}</fifths></key></attributes>" if key is not None else ""
    note = ("<note><rest/><duration>24</duration><voice>1</voice></note>" if rest else
            "<note><pitch><step>C</step><octave>4</octave></pitch><duration>24</duration><voice>1</voice></note>")
    return f"<measure number=\"{n}\">{attrs}{note}</measure>"


def _page(flip):
    bars = [_bar(1, 1, False)] + [_bar(n, None, False) for n in range(2, 7)]
    bars += [_bar(7, 0 if flip else None, True), _bar(8, 1 if flip else None, False)]
    part = lambda i: f"<part id=\"P{i}\">{''.join(bars)}</part>"
    return f"<score-partwise version=\"4.0\">{part(1)}{part(2)}</score-partwise>"


def _outcome(tmp_path, index, flip, ok=True):
    path = tmp_path / f"page-{index:03d}.musicxml"
    path.write_text(_page(flip), encoding="utf-8")
    return SimpleNamespace(index=index, ok=ok, musicxml_path=str(path))


def test_findings_use_real_page_index(tmp_path):
    outcomes = [_outcome(tmp_path, 1, False), _outcome(tmp_path, 3, False, ok=False), _outcome(tmp_path, 4, True)]
    found = _page_layout_findings(outcomes)
    assert [(f["code"], f["page"], f["bar"]) for f in found] == [("spurious_rest_bar", 4, 7)]
    assert found[0]["message"].startswith("page 4 bar 7")


def test_clean_pages_and_no_pages(tmp_path):
    assert _page_layout_findings([_outcome(tmp_path, 1, False)]) == []
    assert _page_layout_findings([]) == []
