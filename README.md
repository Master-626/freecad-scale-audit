# FreeCAD Scale Audit

**Volume can agree while the shape is wrong.** Compare the expected and measured axis extents and volume of a positively scaled solid. A small read-only, offline preflight for parametric CAD exchange and manufacturing handoffs.

![Native FreeCAD torus: correct volume, incorrect axis ratios](docs/scale-comparison.svg)

## Why this exists

[FreeCAD #35168](https://github.com/FreeCAD/FreeCAD/issues/35168), reported December 19, 2026, describes a non-uniform transformation of a torus with a −180° to 180° tube section. The reporter tested FreeCAD 26.3 / OCCT 8.0.2 on macOS. A requested scale of (2.5, 1, 1) could instead produce approximately uniform cube-root-of-2.5 scaling. Because the volume ratio still agrees, a volume-only check misses the problem.

We independently reproduced the same symptom with the **native FreeCAD 1.0.0 / OCCT 7.8.1 Linux build** (build date August 25, 2026). The issue was awaiting confirmation when reviewed on December 28. This is independent verification, not an upstream fix, full compatibility certification, or a claim about every FreeCAD version.

The key invariant for a positive axis-aligned diagonal scale in a common coordinate frame is:

- expected axis extents: original X × sx, original Y × sy, original Z × sz;
- expected volume: original solid volume × sx × sy × sz.

Use both. This test does not infer a transform from volume or a single dimension.

## Native synthetic evidence

The two original native runs each contain seven synthetic box or torus cases. Corresponding files agree byte-for-byte, including 28 source/result BReps in total. The original native review reread all 28 within the documented remeasurement tolerances. The native index records a separate direct `transformGeometry` check. The table rounds dimensions and ratios for display. The CLI reports were regenerated from the unchanged measurement pairs after the precision fixes.

| Case | Requested X/Y/Z extents (mm) | Observed X/Y/Z extents (mm) | Measured volume ratio | Exit |
|---|---|---|---:|---:|
| Torus −180…180, (2.5,1,1) | 75 / 30 / 10 | 40.716 / 40.716 / 13.572 | 2.50000 | **1** |
| Torus −180…180, (1.5,1,1) | 45 / 30 / 10 | 34.341 / 34.341 / 11.447 | 1.50000 | **1** |
| Same torus, uniform (2,2,2) | 60 / 60 / 20 | 60 / 60 / 20 | 8.00000 | 0 |
| Torus 0…360, (2.5,1,1) | 75 / 30 / 10 | 75 / 30 / 10 | 2.50814 | 0 |
| Torus 0…360, (1.5,1,1) | 45 / 30 / 10 | 45 / 30 / 10 | 1.50488 | 0 |
| Box (2.5,1,1) | 25 / 20 / 30 | 25 / 20 / 30 | 2.50000 | 0 |
| Box (2.5,0.5,1.5) | 25 / 10 / 45 | 25 / 10 / 45 | 1.87500 | 0 |

All transformed outputs were reported as valid single solids by the kernel. For both failing torus non-uniform cases, the independent direct `transformGeometry` call raised an OCC error about the knots interval. The positive-section torus controls have correct extents but about **0.326% volume deviation** from the determinant prediction after their native non-uniform transform. That measured deviation is not silently removed. It passes the example 0.5% relative volume tolerance; a user requiring ≤0.1% volume agreement will receive exit 1 even for those controls. The box controls meet the exact volume prediction.

The volume/axis invariants alone cannot prove geometry equality. The native source torus analytic volume is 2π²Rr² (major radius 10 mm, minor radius 5 mm); box volume is 6000 mm³.

## Run the checker

The JSON checker and evidence replay use the Python 3.10+ standard library.

```sh
python scale_audit.py evidence/native-run-1/torus_negative_2p5x.json
python scale_audit.py evidence/native-run-1/torus_positive_2p5x.json --volume-rel 0.001
python -B -m unittest discover -s tests -v
```

| Exit | Meaning |
|---|---|
| **0** | All four supplied measurements agree within tolerance. |
| **1** | At least one measurement disagrees. Check the model and the reported tolerances. |
| **2** | Inconclusive input or arithmetic, unsupported measurement, command error or failed report write. |

JSON reports include the expected and observed measurements, deviations and scope. `volume_agrees_but_axes_do_not` flags the failure illustrated above. The SHA-256 covers the exact input bytes when the file was successfully read and parsed. Read and parse failures omit it. Syntax errors in the command line print usage on stderr.

### Choosing tolerances

The checker accepts each axis within the larger of its relative and absolute limits. `--axis-rel` defaults to 1e-5 and `--volume-rel` to 0.005 (0.5%). Both are fractions of the expected value. Volume has no absolute allowance. Limits are inclusive. A near-uniform error can fit entirely inside the relative limit even on a large part.

The default absolute limit starts at **0.0001 mm**. Two adjustments apply when you omit `--axis-abs-mm`. Check `warning` and `effective_absolute_mm` in each affected `axes_mm` entry. The reported measurements and deviations remain unchanged by the adjustments.

- **Small extents.** The automatic absolute limit is capped at 0.1% of the expected length. This tightens the usual limit below 0.1 mm. A fixed 0.0001 mm would accept the reviewed microscopic torus even though X is roughly 46% short.
- **Enlargement.** A source bounding box can include about 0.0000002 mm of extra width on the reviewed OCCT build. Multiplying this width by a large scale can overstate the prediction. When the observed extent is shorter, the automatic limit can rise to `scale × 0.0000002 mm`, still capped at 0.1%. This matters above 500×, particularly for source extents below 0.02 mm. For example, the measured X of the correct 1000× torus is 3.0000002 mm against a 3.0002 mm prediction. The 0.0001998 mm difference fits the adjusted 0.0002 mm limit.

**An explicit `--axis-abs-mm` disables both adjustments**, even if set to 0.0001. Setting it to zero leaves the relative check alone and can flag amplified padding. These defaults are screening choices. Padding varies by shape and kernel, and a shortfall inside that allowance could also be a real error. Check small or highly magnified features against known dimensions and set explicit limits for the receiving workflow.

The checker multiplies the source volume and all factors exactly from their parsed numeric values before rounding a floating result once. It rejects overflow and lossy subnormal results. Comparisons use the decimal representations of the reported numbers, so 2 → 2.0001 mm meets a 0.0001 mm limit. With zero tolerances, binary floating-point products such as `0.1 × 3` can still differ from `0.3`.

## Capture an actual source/result measurement pair

Run the supplied helper from a trusted FreeCAD Python console, with both shapes in the **same global coordinate frame**, and explicit knowledge of the commanded positive diagonal scale. Use identifiers from your own open document; the example names are placeholders. Do not use arbitrary untrusted macros or open models just to run this utility.

```python
import sys
sys.path.insert(0, "/path/to/freecad-scale-audit")
from freecad_measure import save_pair

source = App.ActiveDocument.getObject("Source").Shape
result = App.ActiveDocument.getObject("Scaled").Shape

save_pair(source, result, (2.5, 1, 1), "/path/to/new-measurement.json")
```

The helper reads `optimalBoundingBox(False, False)`, `Volume`, `isValid()`, and `Solids`. Both operands must be valid top-level solids. A FreeCAD compound is refused even if it contains just one solid alongside a stray vertex. Pass a list or tuple of three finite positive numbers. Strings and booleans are rejected before capture. The helper refuses overwrites and leaves the CAD document untouched. Resolve any failed CAD operation before measuring its result.

Keep private measurements outside this directory. The reports omit source filenames and CAD labels, but dimensions and volumes can still be sensitive. The ignore rules cover a local `measurements/` directory and top-level `*-measurement.json` files.

Input JSON schema is deliberately small: exactly `schema_version: 1`, `measurement_method: "freecad-optimal-bbox-no-triangulation"`, `requested_scale: [sx,sy,sz]`, and `before` / `after` objects with numeric `extents_mm` (three positive numbers), positive numeric `volume_mm3`, boolean `valid`, and integer `solid_count`. The checker does not independently certify the measurements or their provenance. Use the paired native measurement helper rather than rough or rounded screenshot dimensions. The 64 KiB input limit and strict schema avoid uncontrolled input/output growth.

### Repeat the synthetic reproduction

Use a FreeCAD-capable Python environment. For the available Debian-style native module installation, for example:

```sh
mkdir -p .repro-home .repro-cache
PYTHONPATH=/usr/lib/freecad/lib LD_LIBRARY_PATH=/usr/lib/freecad/lib \
  HOME="$PWD/.repro-home" XDG_CACHE_HOME="$PWD/.repro-cache" \
  /usr/bin/python3 -B evidence/reproduce_freecad.py evidence/generated-1

PYTHONPATH=/usr/lib/freecad/lib LD_LIBRARY_PATH=/usr/lib/freecad/lib \
  HOME="$PWD/.repro-home" XDG_CACHE_HOME="$PWD/.repro-cache" \
  /usr/bin/python3 -B evidence/verify_archived_brep.py evidence/native-run-1
```

The reproduction script creates a new directory of synthetic BReps, pairs and a native index. The archive also contains the CLI reports. Verification requires all seven distinct samples, the specified factors, 14 source/result BReps and three positive extents per measurement. The native comparison uses relative 1e-7 or absolute 1e-5 mm for lengths and relative 1e-7 for volume. Repeat verification with `evidence/native-run-2`. Set `SCALE_AUDIT_NATIVE=1` in the same FreeCAD environment when running unittest to enable the native regressions for the reviewed build.

The standard-library tests check the recursive file inventory, 58 hashes, all 14 CLI reports and exits, the generated SVG bytes, analytical source volume and cube-root proportions. They also exercise the verifier with a stand-in for native shape reads. Run `python -B docs/render_evidence_svg.py` to rebuild the chart.

## Scope and release gate

Only positive axis-aligned scaling of valid single solids is supported. Rotations, shears, reflections, different coordinate frames, position/translation and compound geometry are out of scope. The same extents and volume can describe many different shapes; this is not a replacement for full geometry comparison or engineering sign-off. Curved native transforms may approximate geometry; choose tolerances accordingly. `isValid()` is the kernel's basic signal, not proof of fitness.

See [FIX_REPORT.md](FIX_REPORT.md) for the local retest. Hosted Windows/Ubuntu × Python 3.10/3.12/3.13 CI, native Windows and FreeCAD 26.3 remain unverified. The workflow runs the standard-library suite only. Do not publish before independent retest and actual hosted CI acceptance. No upstream contact or endorsement is implied.

[FreeCAD Part scripting documentation](https://github.com/FreeCAD/FreeCAD-documentation/blob/main/wiki/Topological_data_scripting.md) describes geometric transformations. This utility is independent, not affiliated with FreeCAD.

License: MIT for the independent code and synthetic evidence.
