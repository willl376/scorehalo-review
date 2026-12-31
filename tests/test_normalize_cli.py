from scorehalo.normalize import main, remaining_findings

def _notes(count):
    return "".join(
        "<note><pitch><step>C</step><octave>4</octave></pitch><duration>6</duration>"
        "<voice>1</voice><type>quarter</type></note>" for _ in range(count))

SCORE = (
    "<score-partwise><part-list><score-part id='P1'/></part-list><part id='P1'>"
    "<measure number='1'><attributes><divisions>6</divisions>"
    "<time><beats>4</beats><beat-type>4</beat-type></time></attributes>"
    + _notes(3) + "</measure>"
    "<measure number='2'>" + _notes(5) + "</measure>"
    "</part></score-partwise>"
)

def test_remaining_findings_reports_both_problems():
    codes = [f["code"] for f in remaining_findings(SCORE)]
    assert codes == ["voice_short", "voice_long"]

def test_apply_reports_what_is_left_after_fixing(tmp_path, capsys):
    src, out = tmp_path / "in.musicxml", tmp_path / "out.musicxml"
    src.write_text(SCORE, encoding="utf-8")
    assert main([str(src), "--apply", str(out)]) == 0
    text = capsys.readouterr().out
    assert "2 finding(s), 1 fix(es)" in text
    assert "after fixes: 1 finding(s) remain" in text
    assert [f["code"] for f in remaining_findings(out.read_text(encoding="utf-8"))] == ["voice_long"]

def test_report_only_run_has_no_after_section(tmp_path, capsys):
    src = tmp_path / "in.musicxml"
    src.write_text(SCORE, encoding="utf-8")
    main([str(src)])
    assert "after fixes" not in capsys.readouterr().out
