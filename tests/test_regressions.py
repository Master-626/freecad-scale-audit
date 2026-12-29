"""Release review counterexamples, with assertions for the corrected behavior."""
import itertools
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
import xml.etree.ElementTree as ET

from docs import render_evidence_svg as chart
from evidence.verify_archived_brep import verify
from freecad_measure import measure, pair, save_pair
from scale_audit import audit, InvalidInput, METHOD

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "evidence" / "native-run-1"
VERIFIER = ROOT / "evidence" / "verify_archived_brep.py"
ONE = (1, 1, 1)
STRICT = dict(axis_rel=0, axis_abs_mm=0, volume_rel=0)


def solid(extents, volume):
    return dict(extents_mm=list(extents), volume_mm3=volume, valid=True, solid_count=1)


def measurements(scale=ONE, before=1, after=1, source=ONE, result=None):
    return dict(schema_version=1, measurement_method=METHOD, requested_scale=list(scale),
                before=solid(source, before), after=solid(scale if result is None else result, after))


def microscopic_torus():
    return measurements(
        (2.5, 1, 1), 3.947841760435745e-14, 9.86960440108936e-14,
        [6.0200000000000006e-5] * 2 + [2.0200000000000003e-5],
        [8.16325284978472e-5] * 2 + [2.7344176165949068e-5])


def enlarged_torus():
    return measurements(
        (1000,) * 3, 4.934802200544679e-9, 4.934802200544675,
        [0.0030002, 0.0030002, 0.0010002],
        [3.0000001999999992] * 2 + [1.0000001999999997])


class NumericalTests(unittest.TestCase):
    def test_intermediate_subnormal_in_every_axis_order(self):
        for order in itertools.permutations((2e-162, 3e-162, 1e300)):
            for volume, code in ((6e-24, 0), (4.940656458412466e-24, 1)):
                with self.subTest(scale=order, volume=volume):
                    r = audit(measurements(order, after=volume))
                    self.assertEqual(r["volume_mm3"]["expected"], 6e-24)
                    self.assertEqual(r["exit_code"], code)
                    self.assertEqual(r["axis_mismatches"], [])

    def test_recoverable_overflow_and_underflow(self):
        for source, scale, result in (
            (1, (1e200, 1e200, 1e-200), 1e200),
            (1, (1e-200, 1e-200, 1e200), 1e-200),
            (1e-200, (1e200, 1e200, 1e-200), 1),
            (1e200, (1e-200, 1e-200, 1e200), 1),
            (1e200, (2e-162, 3e-162, 1e200), 6e76),
            (1e-300, (1e200, 1e200, 1), 1e100),
            (1e300, (1e-200, 1e-200, 1), 1e-100),
        ):
            with self.subTest(before=source, scale=scale):
                good = audit(measurements(scale, source, result))
                self.assertEqual(good["exit_code"], 0)
                self.assertTrue(math.isclose(good["volume_mm3"]["expected"], result, rel_tol=1e-15))
                bad = audit(measurements(scale, source, result * 0.9))
                self.assertEqual((bad["exit_code"], bad["axis_mismatches"]), (1, []))
        for scale in ((1e200, 1e200, 1e-200), (1e-200, 1e-200, 1e200)):
            # The original review expected an exception even for these finite
            # products. Unit measurements disagree with both predictions.
            self.assertEqual(audit(measurements(scale, result=ONE))["exit_code"], 1)

    def test_unreportable_final_products_are_inconclusive(self):
        for scale in ((1e200,) * 3, (1e-200,) * 3, (2e-162, 3e-162, 1)):
            with self.subTest(scale=scale), self.assertRaises(InvalidInput):
                audit(measurements(scale))
        with self.assertRaises(InvalidInput):
            audit(measurements((5e-324, 1, 1), result=ONE))

    def test_exact_inclusive_limits_and_next_float_outside(self):
        for expected, edge, direction in (
            (2, 2.0001, math.inf), (2, 1.9999, 0),
            (100, 100.001, math.inf), (100, 99.999, 0),
        ):
            for x, code in ((edge, 0), (math.nextafter(edge, direction), 1)):
                d = measurements(source=(expected, 1, 1), result=(x, 1, 1))
                self.assertEqual(audit(d)["exit_code"], code, x)
        self.assertEqual(audit(measurements(after=1.005))["exit_code"], 0)
        self.assertEqual(audit(measurements(after=math.nextafter(1.005, 2)))["exit_code"], 1)

    def test_large_integer_units_are_distinct(self):
        d = measurements(before=2**53, after=2**53 + 1,
                         source=(2**53, 1, 1), result=(2**53 + 1, 1, 1))
        r = audit(d, **STRICT)
        self.assertEqual(r["axis_mismatches"], ["x"])
        self.assertEqual(r["volume_mm3"]["absolute_error"], 1)
        self.assertFalse(r["volume_mm3"]["matches"])
        d["before"] = d["after"].copy()
        d["requested_scale"] = [1.0] * 3
        self.assertEqual(audit(d, **STRICT)["exit_code"], 0)

    def test_decimal_volume_boundaries(self):
        for observed, code in ((0.2985, 0), (math.nextafter(0.2985, 0), 1)):
            d = measurements((3, 1, 1), before=0.1, after=observed)
            r = audit(d)
            self.assertEqual(r["exit_code"], code, observed)
            self.assertEqual(r["volume_mm3"]["expected"], 0.3)
        d = measurements((3, 1, 1), before=0.1, after=0.3)
        r = audit(d, volume_rel=0)
        self.assertEqual(r["exit_code"], 0)
        self.assertEqual(r["volume_mm3"]["absolute_error"], 0)

    def test_strict_comparison_keeps_digits_beyond_float_precision(self):
        # The exact square has an additional 4e-32 beyond the displayed float.
        x = 1.0000000000000002
        d = measurements((x, 1, 1), before=x, after=1.0000000000000004)
        r = audit(d, **STRICT)
        self.assertEqual(r["exit_code"], 1)
        self.assertEqual(r["volume_mm3"]["absolute_error"], 4e-32)


class AxisTests(unittest.TestCase):
    def test_microscopic_fallback_detected_and_fixed_override_warns(self):
        d = microscopic_torus()
        r = audit(d)
        self.assertEqual((r["exit_code"], r["axis_mismatches"]), (1, list("xyz")))
        self.assertTrue(r["volume_agrees_but_axes_do_not"])
        for item in r["axes_mm"].values():
            self.assertLess(item["absolute_error"], 1e-4)
            self.assertGreater(item["relative_error"], 0.35)
            self.assertEqual(item["warning"], "small_extent_absolute_tolerance_capped")
            self.assertAlmostEqual(item["effective_absolute_mm"] / item["expected"], 0.001)
        fixed = audit(d, axis_abs_mm=1e-4)
        self.assertEqual(fixed["exit_code"], 0)
        self.assertIn("mask", fixed["axes_mm"]["x"]["warning"])
        self.assertEqual(audit(d, axis_abs_mm=0)["axis_mismatches"], list("xyz"))

    def test_correct_1000x_and_raw_limit_override(self):
        d = enlarged_torus()
        r = audit(d)
        self.assertEqual((r["exit_code"], r["axis_mismatches"]), (0, []))
        for item in r["axes_mm"].values():
            self.assertAlmostEqual(item["absolute_error"], 0.0001998, places=12)
            self.assertEqual(item["effective_absolute_mm"], 0.0002)
            self.assertEqual(item["warning"], "possible_amplified_source_bbox_padding")
        for limit in (0, 1e-4):
            fixed = audit(d, axis_abs_mm=limit)
            self.assertEqual(fixed["axis_mismatches"], list("xyz"))
            self.assertNotIn("warning", fixed["axes_mm"]["x"])

    def test_decimal_padding_boundary(self):
        for x, code in ((2.3, 0), (math.nextafter(2.3, 0), 1)):
            d = measurements((1000, 1, 1), after=1000, source=(0.0023002, 1, 1),
                             result=(x, 1, 1))
            r = audit(d)
            self.assertEqual(r["exit_code"], code, x)
            self.assertEqual(r["axes_mm"]["x"]["effective_absolute_mm"], 0.0002)

    def test_error_just_above_exact_automatic_cap(self):
        d = measurements(source=(0.0010000000000003999, 1, 1),
                         result=(0.0009990000000003995, 1, 1))
        r = audit(d)
        self.assertEqual((r["exit_code"], r["axis_mismatches"]), (1, ["x"]))

    def test_padding_warning_requires_an_active_uncapped_allowance(self):
        for x, options, warning in (
            (0.0099, dict(axis_abs_mm=1e-4), "absolute_tolerance_can_mask_large_relative_error"),
            (0.009995, {}, "small_extent_absolute_tolerance_capped"),
        ):
            d = measurements((1000, 1, 1), after=1000, source=(1e-5, 1, 1), result=(x, 1, 1))
            r = audit(d, **options)
            self.assertEqual(r["exit_code"], 0)
            self.assertEqual(r["axes_mm"]["x"]["warning"], warning)
        # The cap can also trim padding without reducing the default absolute limit.
        d = measurements((1000, 1, 1), after=1000, source=(0.00015, 1, 1),
                         result=(0.14985, 1, 1))
        x = audit(d)["axes_mm"]["x"]
        self.assertTrue(x["matches"])
        self.assertEqual(x["effective_absolute_mm"], 0.00015)
        self.assertNotIn("warning", x)

    def test_padding_is_directional_and_bounded(self):
        for x, code in ((3, 0), (2.999999, 1), (3.0004, 1)):
            d = enlarged_torus()
            d["after"]["extents_mm"][0] = x
            self.assertEqual(audit(d)["exit_code"], code, x)
        # A very large scale must not permit arbitrarily large relative error.
        d = measurements((1e6, 1, 1), 1e-7, 0.1, (1e-7, 1, 1), (0.05, 1, 1))
        self.assertEqual(audit(d)["axis_mismatches"], ["x"])

    def test_small_correct_measurement_and_relative_override(self):
        d = measurements((1, 1, 1e-8), after=1e-8)
        self.assertEqual(audit(d)["exit_code"], 0)
        d["after"]["extents_mm"][2] = 1.01e-8
        self.assertEqual(audit(d)["exit_code"], 1)
        self.assertEqual(audit(d, axis_rel=0.01)["exit_code"], 0)


class Shape:
    ShapeType = "Solid"
    SubShapes = (SimpleNamespace(ShapeType="Shell"),)
    Solids = [object()]

    def __init__(self, measurement):
        self.extents = measurement["extents_mm"]
        self.Volume = measurement["volume_mm3"]

    def isNull(self):
        return False

    def isValid(self):
        return True

    def optimalBoundingBox(self, triangulation, tolerance):
        x, y, z = self.extents
        return SimpleNamespace(XLength=x, YLength=y, ZLength=z)


class CaptureTests(unittest.TestCase):
    def test_reject_invalid_scales_before_writing(self):
        shape = Shape(solid(ONE, 1))
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "pair.json"
            for scale in ("111", b"111", (True, 1, 1), ["1", "1", "1"], None, (1, 1), [1] * 4,
                          (0, 1, 1), (1, -1, 1), (1, math.inf, 1), (1, 1, math.nan), (10**500, 1, 1)):
                with self.subTest(scale=scale), self.assertRaises(InvalidInput):
                    save_pair(shape, shape, scale, dest)
                self.assertFalse(dest.exists())
        self.assertEqual(pair(shape, shape, [1, 1, 1])["requested_scale"], list(ONE))

    def test_one_solid_compound_on_either_side(self):
        a, b = Shape(solid(ONE, 1)), Shape(solid(ONE, 1))
        for kind in ("Compound", "CompSolid"):
            b.ShapeType = kind
            for source, result in ((a, b), (b, a)):
                with self.assertRaises(InvalidInput):
                    pair(source, result, ONE)

    def test_solid_rejects_direct_non_shell_children(self):
        for kind in ("Vertex", "Edge", "Face"):
            shape = Shape(solid(ONE, 1))
            shape.SubShapes += (SimpleNamespace(ShapeType=kind),)
            with self.subTest(kind=kind), self.assertRaises(InvalidInput):
                measure(shape)

    def test_solid_rejects_non_boundary_orientations_and_nested_strays(self):
        for orient in ("Internal", "External"):
            shape = Shape(solid(ONE, 1))
            shape.SubShapes = (
                SimpleNamespace(ShapeType="Shell", Orientation="Forward"),
                SimpleNamespace(ShapeType="Shell", Orientation=orient),
            )
            with self.subTest(direct_shell=orient), self.assertRaisesRegex(
                InvalidInput, "non_boundary_orientation"
            ):
                measure(shape)
        # Nested stray vertex under a Face
        face = SimpleNamespace(
            ShapeType="Face",
            Orientation="Forward",
            SubShapes=(
                SimpleNamespace(ShapeType="Wire", Orientation="Forward"),
                SimpleNamespace(ShapeType="Vertex", Orientation="Internal"),
            ),
        )
        shell = SimpleNamespace(ShapeType="Shell", Orientation="Forward", SubShapes=(face,))
        shape = Shape(solid(ONE, 1))
        shape.SubShapes = (shell,)
        with self.assertRaisesRegex(InvalidInput, "unexpected_subshape"):
            measure(shape)
        # Nested Internal edge under a Wire
        wire = SimpleNamespace(
            ShapeType="Wire",
            Orientation="Forward",
            SubShapes=(SimpleNamespace(ShapeType="Edge", Orientation="Internal"),),
        )
        face2 = SimpleNamespace(ShapeType="Face", Orientation="Forward", SubShapes=(wire,))
        shell2 = SimpleNamespace(ShapeType="Shell", Orientation="Forward", SubShapes=(face2,))
        shape2 = Shape(solid(ONE, 1))
        shape2.SubShapes = (shell2,)
        with self.assertRaisesRegex(InvalidInput, "non_boundary_orientation"):
            measure(shape2)
        # Valid hollow solid mock (Forward outer shell + Reversed inner shell)
        hollow = Shape(solid(ONE, 1))
        hollow.SubShapes = (
            SimpleNamespace(ShapeType="Shell", Orientation="Forward"),
            SimpleNamespace(ShapeType="Shell", Orientation="Reversed"),
        )
        self.assertEqual(measure(hollow)["volume_mm3"], 1)


class VerifierTests(unittest.TestCase):
    """Substitute only the native reader. The expected values come from a copy."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = shutil.copytree(RUN, Path(tmp.name) / "run")
        self.calls = []

    def read_shape(self, path):
        self.calls.append(path)
        name, side = path.stem.rsplit("-", 1)
        # Use the untouched record as a stand-in for remeasuring a BRep.
        original = json.loads((RUN / (name + ".json")).read_bytes())
        return Shape(original[{"source": "before", "result": "after"}[side]])

    def test_complete_archive_reads_each_brep_once(self):
        self.assertEqual(verify(self.root, self.read_shape), 14)
        self.assertCountEqual(self.calls, self.root.glob("*.brep"))

    def test_incomplete_repeated_extra_or_unsuccessful_cases(self):
        index = self.root / "native-index.json"
        doc = json.loads(index.read_bytes())
        rows = doc["cases"]
        for cases in ([], rows[:-1], rows + [rows[0]], [rows[0], *rows[:-1]]):
            index.write_text(json.dumps(dict(doc, cases=cases)), encoding="utf-8")
            with self.assertRaises(ValueError):
                verify(self.root, self.read_shape)
        for change in (dict(sample="unknown"), dict(transform_shape="raised"),
                       dict(original_unchanged=False), dict(transform_geometry="skipped")):
            cases = [{**rows[0], **change}, *rows[1:]]
            index.write_text(json.dumps(dict(doc, cases=cases)), encoding="utf-8")
            with self.assertRaises(ValueError):
                verify(self.root, self.read_shape)
        self.assertEqual(self.calls, [])

    def test_incomplete_index_metadata_or_direct_measurement(self):
        path = self.root / "native-index.json"
        original = path.read_bytes()
        doc = json.loads(original)
        doc["cases"][-1]["direct_measurement"]["extents_mm"] = []
        for bad in ({"cases": []}, dict(json.loads(original), freecad_version=[]), doc):
            path.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaises(ValueError):
                verify(self.root, self.read_shape)
        self.assertEqual(self.calls, [])

    def test_both_sides_require_three_valid_axes_and_one_solid(self):
        path = self.root / "box_2p5x.json"
        original = path.read_bytes()
        for side in ("before", "after"):
            for change in (dict(extents_mm=[]), dict(extents_mm=[10, 20]),
                           dict(extents_mm=[10, 20, 30, 40]), dict(extents_mm=[True, 20, 30]),
                           dict(extents_mm=[1, 20, 30]), dict(volume_mm3=1), dict(solid_count=True),
                           dict(valid=1)):
                doc = json.loads(original)
                doc[side].update(change)
                path.write_text(json.dumps(doc), encoding="utf-8")
                with self.subTest(side=side, change=change), self.assertRaises(ValueError):
                    verify(self.root, self.read_shape)

    def test_incorrect_scale_duplicate_key_and_missing_pair(self):
        path = self.root / "box_2p5x.json"
        original = path.read_bytes()
        doc = json.loads(original)
        doc["requested_scale"] = [1, 1, 1]
        path.write_text(json.dumps(doc), encoding="utf-8")
        with self.assertRaises(ValueError):
            verify(self.root, self.read_shape)
        path.write_bytes(b'{"schema_version":1,' + original[1:])
        with self.assertRaisesRegex(InvalidInput, "duplicate_json_key"):
            verify(self.root, self.read_shape)
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            verify(self.root, self.read_shape)

    def test_invalid_reread_unreadable_and_missing_brep(self):
        with self.assertRaises(ValueError):
            verify(self.root, lambda _: Shape(solid((1, 1, 1), 0)))

        def failed_read(path):
            raise OSError("BRep read failed")

        with self.assertRaises(OSError):
            verify(self.root, failed_read)
        extra = self.root / "extra.brep"
        extra.write_bytes(b"")
        with self.assertRaises(ValueError):
            verify(self.root, self.read_shape)
        extra.unlink()
        (self.root / "box_2p5x-result.brep").unlink()
        with self.assertRaises(ValueError):
            verify(self.root, self.read_shape)


class ChartTests(unittest.TestCase):
    def test_checked_in_svg_matches_rendered_bytes(self):
        payload = chart.render(json.loads(chart.PAIR.read_bytes())).encode("utf-8")
        ET.fromstring(payload)
        self.assertEqual(payload, chart.OUTPUT.read_bytes())
        self.assertNotIn(b"\r", payload)

    def test_changed_input_updates_annotations_and_verdict(self):
        d = json.loads(chart.PAIR.read_bytes())
        d["requested_scale"] = [3, 1, 1]
        d["after"]["volume_mm3"] = d["before"]["volume_mm3"] * 2
        svg = chart.render(d)
        self.assertIn("requested scale (3, 1, 1)", svg)
        self.assertIn("2.000× measured / 3.000× expected", svg)
        self.assertIn(">DIFFERS<", svg)
        self.assertNotIn(">AGREES<", svg)
        self.assertIn("Volume differs. Axes differ.", svg)
        self.assertIn("Volume agrees. Axes agree.", chart.render(measurements()))


class CliRegressionTests(unittest.TestCase):
    def run_cli(self, raw, *args, stdout=subprocess.PIPE):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.json"
            path.write_bytes(raw)
            cp = subprocess.run([sys.executable, "-B", ROOT / "scale_audit.py", path, *args],
                                stdout=stdout, stderr=subprocess.PIPE, timeout=15)
            self.assertEqual(cp.stderr, b"")
            return cp

    def test_automatic_and_fixed_limits(self):
        for d, default, fixed in ((microscopic_torus(), 1, 0), (enlarged_torus(), 0, 1)):
            raw = json.dumps(d).encode()
            self.assertEqual(self.run_cli(raw).returncode, default)
            self.assertEqual(self.run_cli(raw, "--axis-abs-mm", "0.0001").returncode, fixed)

    def test_strict_integer_identity_scale(self):
        n = 2**55
        for factor in (1, 1.0):
            for extent, volume in ((n, n), (n + 2, n), (n, n + 2)):
                with self.subTest(factor=factor, extent=extent, volume=volume):
                    d = measurements((factor, 1, 1), n, volume, (n, 1, 1), (extent, 1, 1))
                    cp = self.run_cli(json.dumps(d).encode(), "--axis-rel", "0",
                                      "--axis-abs-mm", "0", "--volume-rel", "0")
                    r = json.loads(cp.stdout)
                    self.assertEqual(cp.returncode, int(extent != n or volume != n))
                    self.assertEqual(r["axis_mismatches"], ["x"] if extent != n else [])
                    self.assertEqual(r["volume_mm3"]["matches"], volume == n)
                    self.assertEqual(r["axes_mm"]["x"]["absolute_error"], extent - n)
                    self.assertEqual(r["volume_mm3"]["absolute_error"], volume - n)

    def test_verifier_missing_directory_prints_usage(self):
        cp = subprocess.run([sys.executable, "-B", VERIFIER], capture_output=True, timeout=15)
        self.assertNotEqual(cp.returncode, 0)
        self.assertIn(b"usage", cp.stderr.lower())
        self.assertNotIn(b"Traceback", cp.stderr)

    def test_closed_stdout_exits_two_without_a_second_flush(self):
        read_end, write_end = os.pipe()
        os.close(read_end)
        with os.fdopen(write_end, "wb") as pipe:
            cp = self.run_cli(json.dumps(measurements()).encode(), stdout=pipe)
        self.assertEqual(cp.returncode, 2)

    def test_out_of_range_integer_parse_error(self):
        raw = json.dumps(measurements()).encode().replace(b"[1, 1, 1]", b"[" + b"9" * 5000 + b", 1, 1]", 1)
        cp = self.run_cli(raw)
        self.assertEqual(cp.returncode, 2)
        report = json.loads(cp.stdout)
        self.assertEqual(report["errors"], ["malformed_measurement_json"])
        self.assertNotIn("input_sha256", report)

    def test_negative_zero_tolerances_are_canonical(self):
        cp = self.run_cli(json.dumps(measurements()).encode(),
                          "--axis-rel=-0.0", "--axis-abs-mm=-0.0", "--volume-rel=-0.0")
        self.assertEqual(cp.returncode, 0)
        for value in json.loads(cp.stdout)["tolerances"].values():
            self.assertEqual(value, 0)
            self.assertEqual(math.copysign(1, value), 1)


if os.environ.get("SCALE_AUDIT_NATIVE") == "1":
    import FreeCAD as App
    import Part

    class NativeRegressionTests(unittest.TestCase):
        def test_native_torus_decisions(self):
            for radius, scale, code in ((0.00002, (2.5, 1, 1), 1), (0.001, (1000,) * 3, 0)):
                source = Part.makeTorus(radius, radius / 2, App.Vector(), App.Vector(0, 0, 1),
                                        -180, 180, 360)
                result = source.copy()
                transform = App.Matrix()
                transform.scale(*scale)
                result.transformShape(transform, False, True)
                factor = 2.5 ** (1 / 3) if code else 1000
                self.assertAlmostEqual(result.Faces[0].Surface.MajorRadius, radius * factor, places=12)
                self.assertAlmostEqual(result.Faces[0].Surface.MinorRadius, radius * factor / 2, places=12)
                r = audit(pair(source, result, scale))
                self.assertEqual((r["exit_code"], r["axis_mismatches"]), (code, list("xyz") if code else []))
                self.assertTrue(r["volume_mm3"]["matches"])

        def test_native_compound_has_a_solid_and_a_spare_vertex(self):
            box = Part.makeBox(10, 20, 30)
            compound = Part.Compound([box.copy(), Part.Vertex(App.Vector(4, 2, 6))])
            self.assertEqual(len(compound.Solids), 1)
            with self.assertRaises(InvalidInput):
                pair(box, compound, ONE)

        def test_native_solid_with_internal_vertex(self):
            # The archived box uses reverse numbering. Prepend vertex 35 and
            # attach it directly to the solid with OCCT's internal orientation.
            name = "box_2p5x-source.brep"
            brep = (RUN / name).read_text(encoding="ascii")
            brep = brep.replace("TShapes 34\n", "TShapes 35\nVe\n1e-07\n100 100 100\n0 0\n\n0101101\n*\n")
            brep = brep.replace("+2 0 *", "+2 0 i35 0 *")
            shape = Part.Shape()
            shape.importBrepFromString(brep)
            self.assertEqual(shape.ShapeType, "Solid")
            self.assertTrue(shape.isValid())
            self.assertEqual(shape.SubShapes[-1].Orientation, "Internal")
            self.assertGreater(shape.optimalBoundingBox(False, False).XLength, 90)
            with self.assertRaisesRegex(InvalidInput, "non_shell"):
                measure(shape)
            with tempfile.TemporaryDirectory() as tmp:
                root = shutil.copytree(RUN, Path(tmp) / "run")
                (root / name).write_bytes(brep.encode("ascii"))
                cp = subprocess.run([sys.executable, "-B", VERIFIER, root],
                                    capture_output=True, timeout=90)
                self.assertNotEqual(cp.returncode, 0)
                self.assertIn(b"non_shell", cp.stderr)
                self.assertNotIn(b"Traceback", cp.stderr)

        def test_native_hollow_solid_allows_both_shells(self):
            box = Part.makeBox(10, 20, 30)
            cavity = Part.makeBox(2, 2, 2, App.Vector(1, 1, 1))
            hollow = box.cut(cavity).Solids[0]
            self.assertEqual(len(hollow.Shells), 2)
            self.assertAlmostEqual(measure(hollow)["volume_mm3"], 5992)

        def test_native_solid_rejects_internal_and_external_child_shells(self):
            name = "box_2p5x-source.brep"
            base = (RUN / name).read_text(encoding="ascii")
            shifted = base.replace(
                "Locations 0\n",
                "Locations 1\n1\n1 0 0 100\n0 1 0 0\n0 0 1 0\n",
                1,
            )
            for tag, expected_orient in (("i", "Internal"), ("e", "External")):
                brep = shifted.replace("+2 0 *", f"+2 0 {tag}2 1 *", 1)
                shape = Part.Shape()
                shape.importBrepFromString(brep)
                self.assertEqual(shape.ShapeType, "Solid")
                if expected_orient == "Internal":
                    self.assertTrue(shape.isValid())
                self.assertEqual(shape.SubShapes[-1].ShapeType, "Shell")
                self.assertEqual(shape.SubShapes[-1].Orientation, expected_orient)
                self.assertGreater(shape.optimalBoundingBox(False, False).XLength, 100)
                with self.subTest(orientation=expected_orient), self.assertRaisesRegex(
                    InvalidInput, "non_boundary_orientation"
                ):
                    measure(shape)

        def test_native_solid_rejects_face_with_stray_internal_vertex(self):
            name = "box_2p5x-source.brep"
            brep = (RUN / name).read_text(encoding="ascii")
            brep = brep.replace(
                "TShapes 34\n",
                "TShapes 35\nVe\n1e-07\n100 100 100\n0 0\n\n0101101\n*\n",
                1,
            )
            brep = brep.replace("+4 0 *", "+4 0 i35 0 *", 1)
            shape = Part.Shape()
            shape.importBrepFromString(brep)
            self.assertEqual(shape.ShapeType, "Solid")
            self.assertTrue(shape.isValid())
            self.assertEqual([c.ShapeType for c in shape.SubShapes], ["Shell"])
            self.assertGreater(shape.optimalBoundingBox(False, False).XLength, 90)
            with self.assertRaisesRegex(InvalidInput, "unexpected_subshape"):
                measure(shape)
            with tempfile.TemporaryDirectory() as tmp:
                root = shutil.copytree(RUN, Path(tmp) / "run")
                (root / name).write_bytes(brep.encode("ascii"))
                cp = subprocess.run(
                    [sys.executable, "-B", VERIFIER, root],
                    capture_output=True,
                    timeout=90,
                )
                self.assertNotEqual(cp.returncode, 0)
                self.assertIn(b"unexpected_subshape", cp.stderr)
                self.assertNotIn(b"Traceback", cp.stderr)

        def test_native_normal_solid_passes_measure(self):
            box = Part.makeBox(10, 20, 30)
            m = measure(box)
            self.assertTrue(m["valid"])
            self.assertEqual(m["solid_count"], 1)
            self.assertAlmostEqual(m["volume_mm3"], 6000)
            self.assertEqual([round(v, 6) for v in m["extents_mm"]], [10, 20, 30])

        def test_native_verifier_rejects_damaged_copies(self):
            def run(root):
                return subprocess.run([sys.executable, "-B", VERIFIER, root],
                                      capture_output=True, timeout=90)

            for run_name in ("native-run-1", "native-run-2"):
                cp = run(ROOT / "evidence" / run_name)
                self.assertEqual(cp.returncode, 0, cp.stderr)
                self.assertIn(b"14 archived shapes remeasured successfully", cp.stdout)
            with tempfile.TemporaryDirectory() as tmp:
                root = shutil.copytree(RUN, Path(tmp) / "run")
                data = json.loads((root / "box_2p5x.json").read_bytes())
                data["after"]["extents_mm"] = []
                box = (root / "box_2p5x-source.brep").read_bytes()
                for filename, content in (("native-index.json", b'{"cases":[]}'),
                                          ("box_2p5x.json", json.dumps(data).encode()),
                                          ("box_2p5x-source.brep", box[:len(box) * 9 // 10]),
                                          ("box_2p5x-result.brep", b"invalid\n")):
                    path = root / filename
                    path.write_bytes(content)
                    cp = run(root)
                    self.assertNotEqual(cp.returncode, 0)
                    self.assertNotIn(b"successfully", cp.stdout)
                    self.assertIn(b"Archive verification failed", cp.stderr)
                    self.assertNotIn(b"Traceback", cp.stderr)
                    shutil.copyfile(RUN / filename, path)
