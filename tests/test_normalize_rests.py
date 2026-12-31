import pytest

from scorehalo import normalize

SHORT23 = (
    '<score-partwise version="4.0"><part-list><score-part id="P1"/></part-list>'
    '<part id="P1"><measure number="1"><attributes><divisions>6</divisions>'
    '<time><beats>4</beats><beat-type>4</beat-type></time></attributes>'
    '<note><pitch><step>C</step><octave>4</octave></pitch>'
    '<duration>23</duration><voice>1</voice></note></measure></part></score-partwise>'
)


@pytest.mark.parametrize("units", [1, 2, 3, 4, 5, 7, 11, 23])
def test_rests_are_exact_and_never_zero(units):
    rests = normalize._rests(units, 6, "1", "1")
    durations = [int(r.find("duration").text) for r in rests]
    assert all(d > 0 for d in durations)
    assert sum(durations) == units


def test_one_unit_gap_is_really_filled():
    new_text, findings, changes = normalize.normalize_xml(SHORT23, apply=True)
    assert findings and changes
    assert normalize.remaining_findings(new_text) == []
