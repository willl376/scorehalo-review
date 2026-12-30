from types import SimpleNamespace

from scorehalo.join import layout_findings
from scorehalo.pipeline import _drop_spurious_bars


def _bar(n, key=None, rest=True):
    attrs = f"<attributes><key><fifths>{key}</fifths></key></attributes>" if key is not None else ""
    pitch = "<pitch><step>C</step><octave>4</octave></pitch>"
    note = f"<note>{'<rest/>' if rest else pitch}<duration>24</duration><voice>1</voice></note>"
    return f"<measure number=\"{n}\">{attrs}{note}</measure>"


def _page(back=True):
    bars = [_bar(1, 1, False)] + [_bar(n, None, False) for n in range(2, 7)]
    bars += [_bar(7, 0, True), _bar(8, 1 if back else None, False)]
    part = lambda i: f"<part id=\"P{i}\">{''.join(bars)}</part>"
    return f"<score-partwise version=\"4.0\">{part(1)}{part(2)}</score-partwise>"


def _outcome(tmp_path, back=True):
    path = tmp_path / "page-002.musicxml"
    path.write_text(_page(back), encoding="utf-8")
    return SimpleNamespace(index=2, ok=True, musicxml_path=str(path), measures=8)


def _numbers(path):
    import xml.etree.ElementTree as ET
    root = ET.parse(path).getroot()
    return [[m.get("number") for m in p.findall("measure")] for p in root.findall("part")]


def test_drops_the_flagged_bar_from_every_part(tmp_path):
    o = _outcome(tmp_path)
    records = _drop_spurious_bars([o])
    assert [(r["page"], r["bar"]) for r in records] == [(2, 7)]
    assert _numbers(o.musicxml_path) == [[str(n) for n in range(1, 8)]] * 2
    assert o.measures == 7
    assert (tmp_path / "page-002.musicxml.before-drop").exists()
    assert layout_findings([open(o.musicxml_path, encoding="utf-8").read()]) == []


def test_second_pass_changes_nothing(tmp_path):
    o = _outcome(tmp_path)
    _drop_spurious_bars([o])
    assert _drop_spurious_bars([o]) == []


def test_real_key_change_is_left_alone(tmp_path):
    o = _outcome(tmp_path, back=False)
    before = open(o.musicxml_path, encoding="utf-8").read()
    assert _drop_spurious_bars([o]) == []
    assert open(o.musicxml_path, encoding="utf-8").read() == before
    assert not (tmp_path / "page-002.musicxml.before-drop").exists()
