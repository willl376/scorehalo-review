from scorehalo.pipeline import _joined_normalize

OVERFULL = (
    "<score-partwise version=\"4.0\"><part-list><score-part id=\"P1\"/></part-list><part id=\"P1\">"
    "<measure number=\"1\"><attributes><divisions>6</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>"
    "<note><pitch><step>C</step><octave>4</octave></pitch><duration>30</duration><voice>1</voice></note></measure>"
    "</part></score-partwise>"
)


def test_joined_normalize_reports_findings():
    found = _joined_normalize(OVERFULL)
    assert any(f["code"] == "voice_long" and str(f["measure"]) == "1" for f in found)


def test_joined_normalize_empty_input():
    assert _joined_normalize(None) == []
    assert _joined_normalize("") == []


def test_joined_normalize_never_raises():
    found = _joined_normalize("not xml at all")
    assert found and found[0]["code"] == "normalize_error"
