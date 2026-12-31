from types import SimpleNamespace

from scorehalo import normalize

SHORT = (
    '<score-partwise version="4.0"><part-list><score-part id="P1"/></part-list>'
    '<part id="P1"><measure number="1"><attributes><divisions>6</divisions>'
    '<time><beats>4</beats><beat-type>4</beat-type></time></attributes>'
    '<note><pitch><step>C</step><octave>4</octave></pitch>'
    '<duration>18</duration><voice>1</voice></note></measure></part></score-partwise>'
)


def _outcome(tmp_path):
    path = tmp_path / "page-0001.musicxml"
    path.write_text(SHORT, encoding="utf-8")
    return SimpleNamespace(index=1, ok=True, musicxml_path=str(path)), path


def test_fixed_finding_stays_resolved(tmp_path, monkeypatch):
    monkeypatch.delenv("SCOREHALO_NORMALIZE", raising=False)
    outcome, path = _outcome(tmp_path)
    report = normalize.normalize_outcomes([outcome], apply=True, log=lambda *_: None)
    findings = report["pages"][0]["findings"]
    assert findings and all(f["fixable"] for f in findings)
    assert not any(f.get("still_open") for f in findings)
    assert path.read_text(encoding="utf-8") != SHORT


def test_unfixed_finding_is_reported_open(tmp_path, monkeypatch):
    monkeypatch.delenv("SCOREHALO_NORMALIZE", raising=False)
    outcome, _ = _outcome(tmp_path)
    before = normalize.normalize_xml(SHORT)[1]
    monkeypatch.setattr(normalize, "remaining_findings", lambda text: before)
    lines = []
    report = normalize.normalize_outcomes([outcome], apply=True, log=lines.append)
    findings = report["pages"][0]["findings"]
    assert all(f["still_open"] and not f["fixable"] for f in findings)
    assert any("left for review" in line and "0 left" not in line for line in lines)


def test_report_only_leaves_findings_untouched(tmp_path, monkeypatch):
    monkeypatch.delenv("SCOREHALO_NORMALIZE", raising=False)
    outcome, path = _outcome(tmp_path)
    report = normalize.normalize_outcomes([outcome], apply=False, log=lambda *_: None)
    findings = report["pages"][0]["findings"]
    assert findings and not any("still_open" in f for f in findings)
    assert path.read_text(encoding="utf-8") == SHORT
