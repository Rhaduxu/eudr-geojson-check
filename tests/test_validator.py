import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from eudr_geojson_check import validate_file, validate_text  # noqa: E402
from eudr_geojson_check.validator import (  # noqa: E402
    dumps, fix_data, parse_text, ring_area_m2, ring_self_intersects,
)

EX = ROOT / "examples"


def fc(*features):
    return json.dumps({"type": "FeatureCollection", "features": list(features)})


def feat(geom, **props):
    return {"type": "Feature", "properties": props, "geometry": geom}


def codes(report):
    return {i.code for i in report.issues}


SQUARE = [[-5.530000, 6.820000], [-5.528000, 6.820000], [-5.528000, 6.822000],
          [-5.530000, 6.822000], [-5.530000, 6.820000]]


def square_text(ring_text):
    return ('{"type":"FeatureCollection","features":[{"type":"Feature","properties":{},'
            '"geometry":{"type":"Polygon","coordinates":[' + ring_text + ']}}]}')


SQUARE_TEXT = ("[[-5.530000,6.820000],[-5.528000,6.820000],[-5.528000,6.822000],"
               "[-5.530000,6.822000],[-5.530000,6.820000]]")


class TestExamples(unittest.TestCase):
    def test_valid_example_passes(self):
        r = validate_file(str(EX / "valid.geojson"))
        self.assertTrue(r.ok, [i.to_dict() for i in r.errors])
        self.assertEqual(r.points, 1)
        self.assertEqual(r.polygons, 1)
        self.assertAlmostEqual(r.total_area_ha, 4.9, delta=0.2)

    def test_invalid_example_catches_everything(self):
        r = validate_file(str(EX / "invalid.geojson"))
        self.assertFalse(r.ok)
        for code in ("W001", "E006", "E007", "E012", "E008", "E011", "E004"):
            self.assertIn(code, codes(r), code)


class TestRules(unittest.TestCase):
    def test_not_feature_collection(self):
        self.assertIn("E002", codes(validate_text('{"type":"Feature"}')))

    def test_bad_json(self):
        self.assertIn("E001", codes(validate_text("{not json")))

    def test_empty(self):
        self.assertIn("E013", codes(validate_text(fc())))

    def test_trailing_zeros_count_as_precision(self):
        r = validate_text(square_text(SQUARE_TEXT))
        self.assertNotIn("E007", codes(r))

    def test_integer_coordinates_fail_precision(self):
        r = validate_text('{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"Area":1},'
                          '"geometry":{"type":"Point","coordinates":[10,20]}}]}')
        self.assertIn("E007", codes(r))

    def test_point_without_area_warns(self):
        r = validate_text('{"type":"FeatureCollection","features":[{"type":"Feature","properties":{},'
                          '"geometry":{"type":"Point","coordinates":[10.123456,20.123456]}}]}')
        self.assertTrue(r.ok)
        self.assertIn("W003", codes(r))

    def test_too_few_positions(self):
        r = validate_text(square_text("[[-5.530000,6.820000],[-5.528000,6.820000],[-5.530000,6.820000]]"))
        self.assertIn("E009", codes(r))

    def test_degenerate_ring(self):
        r = validate_text(square_text(
            "[[-5.530000,6.820000],[-5.529000,6.820000],[-5.528000,6.820000],[-5.530000,6.820000]]"))
        self.assertIn("E010", codes(r))

    def test_duplicate_geometry_warns(self):
        g = '{"type":"Feature","properties":{"Area":1},"geometry":{"type":"Point","coordinates":[10.123456,20.123456]}}'
        r = validate_text('{"type":"FeatureCollection","features":[' + g + "," + g + "]}")
        self.assertIn("W004", codes(r))

    def test_multipolygon_ok(self):
        txt = ('{"type":"FeatureCollection","features":[{"type":"Feature","properties":{},'
               '"geometry":{"type":"MultiPolygon","coordinates":[[' + SQUARE_TEXT + ']]}}]}')
        self.assertTrue(validate_text(txt).ok)

    def test_hole_reduces_area(self):
        hole = ("[[-5.529500,6.820500],[-5.529500,6.821500],[-5.528500,6.821500],"
                "[-5.528500,6.820500],[-5.529500,6.820500]]")
        r_full = validate_text(square_text(SQUARE_TEXT))
        r_hole = validate_text(square_text(SQUARE_TEXT + "," + hole))
        self.assertTrue(r_hole.ok)
        self.assertLess(r_hole.total_area_ha, r_full.total_area_ha)


class TestGeometry(unittest.TestCase):
    def test_area_one_hectare(self):
        # ~100 m x 100 m square at the equator
        d = 100 / 111319.49
        ring = [(0, 0), (d, 0), (d, d), (0, d), (0, 0)]
        self.assertAlmostEqual(ring_area_m2(ring) / 10000, 1.0, delta=0.01)

    def test_self_intersection(self):
        bow = [(0, 0), (1, 1), (1, 0), (0, 1), (0, 0)]
        self.assertTrue(ring_self_intersects(bow))
        self.assertFalse(ring_self_intersects([(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]))


class TestFix(unittest.TestCase):
    def test_fix_closes_ring_and_keeps_precision(self):
        txt = square_text("[[-5.530000,6.820000],[-5.528000,6.820000],[-5.528000,6.820000],"
                          "[-5.528000,6.822000],[-5.530000,6.822000]]")
        data, changes = fix_data(parse_text(txt))
        self.assertEqual(len(changes), 1)
        out = dumps(data)
        self.assertIn("-5.530000", out)
        self.assertTrue(validate_text(out).ok)


class TestCli(unittest.TestCase):
    def run_cli(self, *args):
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        return subprocess.run([sys.executable, "-m", "eudr_geojson_check", *args],
                              capture_output=True, text=True, env=env)

    def test_exit_codes(self):
        self.assertEqual(self.run_cli(str(EX / "valid.geojson")).returncode, 0)
        self.assertEqual(self.run_cli(str(EX / "invalid.geojson")).returncode, 1)

    def test_json_output(self):
        res = self.run_cli("--format", "json", str(EX / "valid.geojson"))
        data = json.loads(res.stdout)
        self.assertTrue(data[0]["ok"])

    def test_fix_flag(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "fixed.geojson")
            src = os.path.join(d, "open.geojson")
            with open(src, "w") as fh:
                fh.write(square_text("[[-5.530000,6.820000],[-5.528000,6.820000],"
                                     "[-5.528000,6.822000],[-5.530000,6.822000]]"))
            res = self.run_cli("--fix", out, src)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertTrue(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
