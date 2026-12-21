import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from scorehalo.backends.audiveris_backend import (
    _combine,
    _find_outputs,
    _java_env,
    _version_key,
)


def _score(parts, bars):
    plist = "".join(
        f'<score-part id="P{i}"><part-name>P{i}</part-name></score-part>'
        for i in range(1, parts + 1)
    )
    body = ""
    for i in range(1, parts + 1):
        measures = ""
        for m in range(1, bars + 1):
            attrs = (
                "<attributes><divisions>1</divisions><key><fifths>0</fifths></key>"
                "<time><beats>4</beats><beat-type>4</beat-type></time>"
                "<clef><sign>G</sign><line>2</line></clef></attributes>"
                if m == 1
                else ""
            )
            measures += (
                f'<measure number="{m}">{attrs}<note><pitch><step>C</step>'
                "<octave>4</octave></pitch><duration>4</duration><type>whole</type></note></measure>"
            )
        body += f'<part id="P{i}">{measures}</part>'
    return (
        f'<score-partwise version="4.0"><part-list>{plist}</part-list>{body}</score-partwise>'
    )


def _write_mxl(path, xml):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("score.xml", xml)


class AudiverisHardeningTests(unittest.TestCase):
    def test_version_key_orders_numerically(self):
        paths = ["/x/app-5.10/bin/Audiveris", "/x/app-5.9/bin/Audiveris"]
        self.assertTrue(sorted(paths, key=_version_key)[-1].endswith("app-5.10/bin/Audiveris"))

    def test_java_env_sets_headless_when_missing(self):
        self.assertEqual(_java_env({})["JAVA_OPTS"], "-Djava.awt.headless=true")

    def test_java_env_appends_to_existing_options(self):
        base = {"JAVA_OPTS": "-Xmx2g"}
        env = _java_env(base)
        self.assertEqual(env["JAVA_OPTS"], "-Xmx2g -Djava.awt.headless=true")
        self.assertEqual(base["JAVA_OPTS"], "-Xmx2g")

    def test_java_env_does_not_duplicate_headless(self):
        base = {"JAVA_OPTS": "-Djava.awt.headless=false -Xmx1g"}
        self.assertEqual(_java_env(base)["JAVA_OPTS"], base["JAVA_OPTS"])

    def test_find_outputs_orders_movements_numerically(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("page-0001.mvt2.mxl", "page-0001.mvt10.mxl", "page-0001.mvt1.mxl", "other.mxl"):
                (Path(tmp) / name).write_bytes(b"")
            found = [p.name for p in _find_outputs(Path(tmp), "page-0001")]
        self.assertEqual(found, ["page-0001.mvt1.mxl", "page-0001.mvt2.mxl", "page-0001.mvt10.mxl"])

    def test_combine_warns_when_part_counts_differ(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "p.mvt1.mxl", Path(tmp) / "p.mvt2.mxl"
            _write_mxl(a, _score(1, 2))
            _write_mxl(b, _score(2, 3))
            joined, warnings = _combine([a, b])
        root = ET.fromstring(joined)
        parts = root.findall("part")
        self.assertEqual(len(parts), 2)
        self.assertEqual([len(p.findall("measure")) for p in parts], [5, 5])
        self.assertEqual(len(warnings), 2)
        self.assertIn("differing part counts", warnings[1])

    def test_combine_single_movement_has_no_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "p.mxl"
            _write_mxl(a, _score(1, 2))
            _, warnings = _combine([a])
        self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main()
