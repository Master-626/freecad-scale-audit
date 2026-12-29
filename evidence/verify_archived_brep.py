"""Re-measure all seven synthetic source/result pairs, read-only."""
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence.reproduce_freecad import CASES
from freecad_measure import measure
from scale_audit import exact_fields, measure as validate_measurement, read_pair, validate_pair

SIDES = ("source", "result")


def check_index(index):
    exact_fields(index, ("cases", "freecad_version", "occt_version"))
    version = index["freecad_version"]
    if (not isinstance(version, list) or len(version) != 3
            or not all(isinstance(v, str) and v for v in version)
            or not isinstance(index["occt_version"], str) or not index["occt_version"]):
        raise ValueError("missing native version information")
    rows = index["cases"]
    if (not isinstance(rows, list) or len(rows) != 7
            or not all(isinstance(row, dict) and isinstance(row.get("sample"), str) for row in rows)
            or {row["sample"] for row in rows} != set(CASES)):
        raise ValueError("expected each of the seven native cases exactly once")
    for row in rows:
        if row.get("transform_shape") != "returned" or row.get("original_unchanged") is not True:
            raise ValueError("incomplete native transform: " + row["sample"])
        if row.get("transform_geometry") == "returned":
            validate_measurement(row.get("direct_measurement"))
        elif (row.get("transform_geometry") != "raised"
              or not isinstance(row.get("geometry_exception_type"), str)
              or not row["geometry_exception_type"]
              or type(row.get("knots_interval_error")) is not bool):
            raise ValueError("incomplete geometry control: " + row["sample"])


def verify(root, read_shape):
    """Read only predefined paths. Both stored and remeasured values must be valid."""
    root = Path(root)
    _, index = read_pair(root / "native-index.json")
    check_index(index)
    required = {root / f"{name}-{side}.brep" for name in CASES for side in SIDES}
    if set(root.rglob("*.brep")) != required:
        raise ValueError("expected exactly 14 archived BReps")

    count = 0
    for name, (_, factors) in CASES.items():
        _, doc = read_pair(root / (name + ".json"))
        scale, before, after = validate_pair(doc)
        if tuple(scale) != factors:
            raise ValueError("unexpected requested scale: " + name)
        for side, (extents, volume) in zip(SIDES, (before, after), strict=True):
            path = root / f"{name}-{side}.brep"
            if path.is_symlink() or not path.is_file():
                raise ValueError("expected a regular BRep: " + path.name)
            measured, measured_volume = validate_measurement(measure(read_shape(path)))
            if (not all(math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-5)
                        for a, b in zip(measured, extents, strict=True))
                    or not math.isclose(measured_volume, volume, rel_tol=1e-7)):
                raise ValueError("archived shape measurement mismatch: " + path.name)
            count += 1
    if count != 14:
        raise ValueError("incomplete archive remeasurement")
    return count


def main(root):
    import FreeCAD  # Initialize the application before importing Part.
    import Part

    def read_shape(path):
        shape = Part.Shape()
        shape.read(str(path))
        return shape

    count = verify(root, read_shape)
    print(f"{count} archived shapes remeasured successfully")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: verify_archived_brep.py ARCHIVE_DIRECTORY")
    try:
        main(sys.argv[1])
    except (ImportError, ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
        sys.exit(f"Archive verification failed: {exc}")
