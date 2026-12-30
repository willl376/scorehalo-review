
import xml.etree.ElementTree as ET
from scorehalo.normalize import find_leading_gap, fix_leading_gap, _timeline

def note(dur, voice, staff, step="C", octave=4, chord=False, typ="quarter"):
    c = "<chord/>" if chord else ""
    return f"<note>{c}<pitch><step>{step}</step><octave>{octave}</octave></pitch><duration>{dur}</duration><voice>{voice}</voice><type>{typ}</type><staff>{staff}</staff></note>"

def bar23(fwd=12, back=30):
    x = "<measure number='23'>"
    x += note(12,1,1,"E",5,typ="half") + note(12,1,1,"E",4,True,"half")
    x += note(4,1,1,"C",5) + note(4,1,1,"E",5) + note(4,1,1,"C",5)
    x += "<backup><duration>24</duration></backup>"
    x += f"<forward><duration>{fwd}</duration></forward>"
    x += note(6,2,1,"G",4) + note(6,2,1,"B",4,True)
    x += note(12,2,1,"G",4,typ="half") + note(12,2,1,"E",4,True,"half")
    x += f"<backup><duration>{back}</duration></backup>"
    x += note(12,5,2,"B",2,typ="half") + note(12,5,2,"C",3,typ="half")
    x += "<backup><duration>24</duration></backup>"
    x += note(24,6,2,"E",2,typ="whole")
    return ET.fromstring(x + "</measure>")

def test_finds_compensating_gap():
    plans = find_leading_gap(bar23(), 24)
    assert len(plans) == 1 and plans[0]["over"] == 6 and plans[0]["gap"] == 12

def test_fix_shrinks_forward_and_backup():
    m = bar23()
    changes = fix_leading_gap(m, 24)
    assert changes[0]["from"] == 12 and changes[0]["to"] == 6
    assert [int(b.findtext("duration")) for b in m.findall("backup")] == [24, 24, 24]
    assert int(m.find("forward").findtext("duration")) == 6
    assert set(_timeline(m)[0].values()) == {24}

def test_already_correct_bar_untouched():
    assert find_leading_gap(bar23(6, 24), 24) == []

def test_overflow_without_compensating_backup_not_touched():
    assert find_leading_gap(bar23(12, 24), 24) == []

def test_gap_smaller_than_overflow_not_touched():
    assert find_leading_gap(bar23(3, 30), 24) == []
