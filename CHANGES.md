# 2026-12-28 — initial private candidate

- Independently reproduced the axis error described in FreeCAD #35168 with two native non-uniform torus cases on Linux FreeCAD 1.0.0 / OCCT 7.8.1. Five controls, including a uniform torus and two boxes.
- Measured exact-geometry optimal extents, volume and native one-solid validity. Two runs agree; all 28 archived source/result BReps remeasured natively. Paired checks and documented tolerances, including the actual 0.326% volume deviation on the positive-section torus controls.
- Offline stdlib CLI, opt-in read-only FreeCAD measurement helper, native generation/readback scripts and visual comparison. Strict bounded JSON input, no paths or labels in reports.
- 29 tests per Linux Python 3.12 and 3.13; 58/58 archive digests and 14/14 CLI replay; .gitattributes preserves exact evidence. Six-job proposed hosted CI not executed. Independent release review required; no GitHub publication.
