"""Independent synthetic witness for FreeCAD #35168; no user models."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from freecad_measure import measure, save_pair

# The verifier uses the same seven names and requested factors. A section
# specifies the two torus angles. The box controls have no section.
CASES = {
    "torus_negative_2p5x": ((-180, 180), (2.5, 1, 1)),
    "torus_negative_1p5x": ((-180, 180), (1.5, 1, 1)),
    "torus_negative_uniform": ((-180, 180), (2, 2, 2)),
    "torus_positive_2p5x": ((0, 360), (2.5, 1, 1)),
    "torus_positive_1p5x": ((0, 360), (1.5, 1, 1)),
    "box_2p5x": (None, (2.5, 1, 1)),
    "box_anisotropic": (None, (2.5, 0.5, 1.5)),
}


def main(output):
    import FreeCAD as App
    import Part

    root = Path(output)
    root.mkdir(parents=True, exist_ok=False)
    rows = []
    for name, (section, scale) in CASES.items():
        row = {"sample": name}
        if section is None:
            source = Part.makeBox(10, 20, 30, App.Vector(3, -4, 11))
        else:
            source = Part.makeTorus(10, 5, App.Vector(0, 0, 0), App.Vector(0, 0, 1), *section, 360)
        initial = measure(source)
        transform = App.Matrix()
        transform.scale(*scale)
        clone = source.copy()
        try:
            # Same mutation contract as the issue's minimal witness.
            clone.transformShape(transform, False, True)
        except Exception as exc:
            row["transform_shape"] = "raised"
            row["exception_type"] = type(exc).__name__
            row["original_unchanged"] = measure(source) == initial
        else:
            # I/O failures must not be mislabeled as transform failures.
            doc = save_pair(source, clone, scale, root / (name + ".json"))
            source.exportBrep(str(root / (name + "-source.brep")))
            clone.exportBrep(str(root / (name + "-result.brep")))
            row["transform_shape"] = "returned"
            row["original_unchanged"] = measure(source) == initial == doc["before"]
        # Separate direct transformGeometry control, not the audited result.
        try:
            result = source.copy().transformGeometry(transform)
            row["transform_geometry"] = "returned"
            row["direct_measurement"] = measure(result)
        except Exception as exc:
            row["transform_geometry"] = "raised"
            row["geometry_exception_type"] = type(exc).__name__
            # Synthetic sample only. Record the known error without exporting
            # potentially sensitive exception/path text.
            row["knots_interval_error"] = "Knots interval values too close" in str(exc)
        rows.append(row)
    index = {"freecad_version": list(App.Version()[:3]), "occt_version": Part.OCC_VERSION, "cases": rows}
    (root / "native-index.json").write_text(
        json.dumps(index, sort_keys=True, indent=2, allow_nan=False) + "\n",
        encoding="utf-8", newline="\n")
    print("wrote", len(rows), "cases")

if __name__ == "__main__":
    main(sys.argv[1])
