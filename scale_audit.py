#!/usr/bin/env python3
"""Read-only axis-aligned scale check for paired solid measurements."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import stat
import sys
from fractions import Fraction
from pathlib import Path

MAX_BYTES = 64 * 1024
METHOD = "freecad-optimal-bbox-no-triangulation"
SCOPE = ("Positive axis-aligned scaling in one coordinate frame; extents and "
         "volume only. Not a geometry, topology, placement or manufacturing certification.")
AXES = ("x", "y", "z")
DEFAULT_AXIS_REL = 1e-5
DEFAULT_AXIS_ABS_MM = 1e-4
MAX_AUTO_FRACTION = Fraction("0.001")
# Observed extra width in optimalBoundingBox, not a correction to every shape.
BBOX_PADDING_MM = Fraction("2e-7")
_AUTO = object()


class InvalidInput(ValueError):
    pass


def number(value, *, nonnegative=False):
    if type(value) not in (int, float):
        raise InvalidInput("expected_numeric_value")
    try:
        finite = math.isfinite(value)
    except OverflowError:
        raise InvalidInput("nonfinite_value") from None
    if not finite or (value < 0 if nonnegative else value <= 0):
        raise InvalidInput("nonfinite_or_out_of_range_value")
    # Preserve integer precision and canonicalize negative zero in tolerances.
    return value if value else 0.0


def exact_fields(obj, fields):
    if not isinstance(obj, dict) or set(obj) != set(fields):
        raise InvalidInput("unexpected_or_missing_fields")


def vec3(value):
    if not isinstance(value, list) or len(value) != 3:
        raise InvalidInput("expected_three_axes")
    return [number(x) for x in value]


def measure(doc):
    exact_fields(doc, ("extents_mm", "volume_mm3", "valid", "solid_count"))
    if doc["valid"] is not True or type(doc["solid_count"]) is not int or doc["solid_count"] != 1:
        raise InvalidInput("measurement_not_one_valid_solid")
    return vec3(doc["extents_mm"]), number(doc["volume_mm3"])


def _fraction(value):
    """Use the parsed decimal spelling for floats and every digit of an int."""
    return Fraction(str(value)) if type(value) is float else Fraction(value)


def product(*values):
    """Keep the exact product through the comparison, checking only its range here."""
    exact = math.prod(map(_fraction, values))
    try:
        result = float(exact)
    except OverflowError:
        raise InvalidInput("derived_value_nonfinite") from None
    if result < sys.float_info.min and _fraction(result) != exact:
        raise InvalidInput("derived_value_underflow")
    number(result)
    return exact


def _display_product(target, factors):
    # Preserve JSON integers, including large integer results with a 1.0 factor.
    if target.denominator == 1 and (all(type(v) is int for v in factors)
                                    or target > 2**53 and any(type(v) is int for v in factors)):
        return target.numerator
    # Native captures contain floats throughout. Schema 1 displays their
    # binary product rounded once, which can differ in the last digit.
    if all(type(v) is float for v in factors):
        try:
            return float(math.prod(map(Fraction, factors)))
        except OverflowError:
            pass
    return float(target)


def report_check(expected, actual, relative, absolute, *, factors=()):
    target = _fraction(expected)
    actual = number(actual)
    observed = _fraction(actual)
    error = abs(observed - target)
    limit = max(_fraction(absolute), target * _fraction(relative))
    matches = error <= limit

    # Keep schema 1 deviations relative to the displayed value unless rounding
    # would reverse the decision or turn exact agreement into a discrepancy.
    displayed = _display_product(target, factors) if factors else float(target)
    shown_target = _fraction(displayed)
    shown_error = abs(observed - shown_target)
    if (shown_error <= limit) == matches and error:
        error, target = shown_error, shown_target
    elif shown_target != target:
        displayed = float(target)
    try:
        rel_error = float(error / target)
    except OverflowError:
        raise InvalidInput("derived_value_nonfinite") from None
    return {
        "expected": displayed,
        "observed": actual,
        "absolute_error": float(error),
        "relative_error": rel_error,
        "matches": matches,
    }


def validate_pair(doc):
    exact_fields(doc, ("schema_version", "measurement_method", "requested_scale", "before", "after"))
    if type(doc["schema_version"]) is not int or doc["schema_version"] != 1 or doc["measurement_method"] != METHOD:
        raise InvalidInput("unsupported_measurement_schema")
    scale = vec3(doc["requested_scale"])
    return scale, measure(doc["before"]), measure(doc["after"])


def axis_check(source, observed, scale, relative, absolute, automatic):
    expected = product(source, scale)
    cap = expected * MAX_AUTO_FRACTION
    absolute = _fraction(absolute)
    relative = _fraction(relative)
    # A padded source can make the prediction too long. Allow at most the
    # amplified source padding, only in this direction and within the cap.
    padding = Fraction(0)
    if automatic and scale > 1 and _fraction(observed) < expected:
        padding = _fraction(scale) * BBOX_PADDING_MM
    effective = min(cap, max(absolute, padding)) if automatic else absolute
    check = report_check(expected, observed, relative, effective, factors=(source, scale))
    if effective != absolute:
        check["effective_absolute_mm"] = float(effective)
    if absolute > cap:
        check["warning"] = ("small_extent_absolute_tolerance_capped" if automatic
                            else "absolute_tolerance_can_mask_large_relative_error")
    elif automatic and padding <= cap and padding > max(absolute, expected * relative):
        check["warning"] = "possible_amplified_source_bbox_padding"
    return check


def audit(doc, axis_rel=DEFAULT_AXIS_REL, axis_abs_mm=_AUTO, volume_rel=0.005):
    """Consume a measurement pair, never arbitrary FreeCAD documents."""
    scale, (before_extent, before_volume), (after_extent, after_volume) = validate_pair(doc)
    axis_rel = number(axis_rel, nonnegative=True)
    automatic = axis_abs_mm is _AUTO
    axis_abs_mm = DEFAULT_AXIS_ABS_MM if automatic else number(axis_abs_mm, nonnegative=True)
    volume_rel = number(volume_rel, nonnegative=True)
    if axis_rel > 1 or volume_rel > 1:
        raise InvalidInput("relative_tolerance_exceeds_one")
    axes = {}
    for i, axis in enumerate(AXES):
        axes[axis] = axis_check(before_extent[i], after_extent[i], scale[i],
                                axis_rel, axis_abs_mm, automatic)
    factors = (before_volume, *scale)
    volume = report_check(product(*factors), after_volume, volume_rel, 0, factors=factors)
    mismatches = [axis for axis in AXES if not axes[axis]["matches"]]
    rc = int(bool(mismatches) or not volume["matches"])
    return {
        "schema_version": 1,
        "status": "measured_scale_mismatch" if rc else "no_measured_scale_mismatch",
        "exit_code": rc,
        "measurement_method": METHOD,
        "requested_scale": scale,
        "tolerances": {"axis_relative": axis_rel, "axis_absolute_mm": axis_abs_mm,
                       "volume_relative": volume_rel},
        "axes_mm": axes,
        "axis_mismatches": mismatches,
        "volume_mm3": volume,
        "volume_agrees_but_axes_do_not": volume["matches"] and bool(mismatches),
        "scope": SCOPE,
    }


def pairs(items):
    out = {}
    for key, value in items:
        if key in out:
            raise InvalidInput("duplicate_json_key")
        out[key] = value
    return out


def bad_constant(_):
    raise InvalidInput("nonfinite_json_constant")


def bounded_int(token):
    # Even the largest finite binary64 value has only 309 decimal digits.
    # Keep parsing deterministic across Python's configurable digit limits.
    if len(token.lstrip("-")) > 309:
        raise InvalidInput("malformed_measurement_json")
    return int(token)


def read_pair(path):
    # Check the opened descriptor so replacing a file with a FIFO cannot
    # bypass the regular-file check or block a POSIX reader.
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise InvalidInput("not_a_regular_file")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(MAX_BYTES + 1)
    finally:
        os.close(fd)
    if len(raw) > MAX_BYTES:
        raise InvalidInput("measurement_file_too_large")
    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs,
                         parse_int=bounded_int, parse_constant=bad_constant)
    except InvalidInput:
        raise
    except (ValueError, RecursionError):
        raise InvalidInput("malformed_measurement_json") from None
    return raw, doc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--axis-rel", type=float, default=DEFAULT_AXIS_REL)
    parser.add_argument("--axis-abs-mm", type=float, default=_AUTO,
                        help="fixed absolute limit in mm, overriding automatic size and padding limits")
    parser.add_argument("--volume-rel", type=float, default=0.005)
    args = parser.parse_args(argv)
    raw = None
    try:
        raw, doc = read_pair(args.file)
        report = audit(doc, args.axis_rel, args.axis_abs_mm, args.volume_rel)
    except InvalidInput as exc:
        report = {"schema_version": 1, "status": "inconclusive", "exit_code": 2, "errors": [str(exc)], "scope": SCOPE}
    except (OSError, MemoryError, OverflowError, ValueError) as exc:
        report = {"schema_version": 1, "status": "inconclusive", "exit_code": 2, "errors": [type(exc).__name__], "scope": SCOPE}
    if raw is not None:
        report["input_sha256"] = hashlib.sha256(raw).hexdigest()
    try:
        print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False), flush=True)
    except OSError:
        # Avoid a second flush at interpreter shutdown changing exit 2 to 120.
        try:
            sys.stdout.close()
        except OSError:
            pass
        return 2
    return report["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
