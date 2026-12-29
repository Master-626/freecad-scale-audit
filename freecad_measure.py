"""FreeCAD-side read-only helper. No imports of or changes to documents."""
import json
from pathlib import Path

from scale_audit import InvalidInput, METHOD, vec3


def measure(shape):
    if shape.isNull():
        raise InvalidInput("cannot measure null shape")
    # A compound can contain a single solid and unrelated faces or vertices.
    # FreeCAD exposes the top-level type even when Solids has length one.
    if hasattr(shape, "ShapeType") and shape.ShapeType != "Solid":
        raise InvalidInput("expected_top_level_solid")
    # OCCT accepts internal vertices, edges and faces directly on a solid.
    # They can enlarge its bounds without contributing to its volume.
    if any(child.ShapeType != "Shell" for child in getattr(shape, "SubShapes", ())):
        raise InvalidInput("solid_contains_non_shell_geometry")
    # Use exact-geometry optimal bounds instead of potentially loose or
    # display-mesh-dependent Shape.BoundBox.
    bbox = shape.optimalBoundingBox(False, False)
    return {
        "extents_mm": [float(bbox.XLength), float(bbox.YLength), float(bbox.ZLength)],
        "volume_mm3": float(shape.Volume),
        "valid": bool(shape.isValid()),
        "solid_count": len(shape.Solids),
    }


def pair(source_shape, result_shape, requested_scale):
    if not isinstance(requested_scale, (list, tuple)) or len(requested_scale) != 3:
        raise InvalidInput("expected_three_axes")
    scale = vec3(list(requested_scale))
    return {
        "schema_version": 1,
        "measurement_method": METHOD,
        # Retain the archived float format without rounding large integers.
        "requested_scale": [float(s) if s <= 2**53 else s for s in scale],
        "before": measure(source_shape),
        "after": measure(result_shape),
    }


def save_pair(source_shape, result_shape, requested_scale, output):
    """Write a new standalone JSON file; refuse overwrite."""
    doc = pair(source_shape, result_shape, requested_scale)
    payload = json.dumps(doc, sort_keys=True, indent=2, allow_nan=False) + "\n"
    with Path(output).open("x", encoding="utf-8", newline="\n") as f:
        f.write(payload)
    return doc
