
from scorehalo.join import layout_findings


def _bar(n, key=None, rest=True):
    attrs = f"<attributes><key><fifths>{key}</fifths></key></attributes>" if key is not None else ""
    note = ("<note><rest/><duration>24</duration><voice>1</voice></note>" if rest else
            "<note><pitch><step>C</step><octave>4</octave></pitch><duration>24</duration><voice>1</voice></note>")
    return f"<measure number=\"{n}\">{attrs}{note}</measure>"


def _page(bars_by_part):
    parts = "".join(f"<part id=\"P{i + 1}\">{''.join(bars)}</part>" for i, bars in enumerate(bars_by_part))
    return f"<score-partwise version=\"4.0\">{parts}</score-partwise>"


def _bars(flip=True, rest=True, back=True):
    out = [_bar(1, 1, False)] + [_bar(n, None, False) for n in range(2, 7)]
    out.append(_bar(7, 0 if flip else None, rest))
    out.append(_bar(8, 1 if back else None, False))
    return out


def _codes(doc):
    return [f["code"] for f in layout_findings([doc])]


def test_flags_rest_only_key_flip_bar():
    found = layout_findings([_page([_bars(), _bars()])])
    spurious = [f for f in found if f["code"] == "spurious_rest_bar"]
    assert len(spurious) == 1 and spurious[0]["bar"] == 7 and spurious[0]["page"] == 1


def test_real_key_change_that_stays_is_not_flagged():
    assert "spurious_rest_bar" not in _codes(_page([_bars(back=False), _bars(back=False)]))


def test_rest_bar_without_key_change_is_not_flagged():
    assert "spurious_rest_bar" not in _codes(_page([_bars(flip=False), _bars(flip=False)]))


def test_bar_with_notes_is_not_flagged():
    assert "spurious_rest_bar" not in _codes(_page([_bars(rest=False), _bars(rest=False)]))


def test_one_part_with_notes_blocks_the_flag():
    assert "spurious_rest_bar" not in _codes(_page([_bars(), _bars(rest=False)]))
