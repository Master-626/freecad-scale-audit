# FreeCAD Scale Audit fixes · 2026-12-29

## Changes

- The checker multiplies all volume factors before rounding. All six orders accept `6e-24` and reject `4.940656458412466e-24`. Decimal tolerance boundaries are inclusive, and adjacent large integers stay distinct. Zero tolerance still compares rounded binary floating-point products strictly.
- Automatic absolute limits now cap errors at 0.1% of expected length and allow for up to `scale × 2e-7 mm` of source padding on shortfalls during enlargement, subject to the same cap. The microscopic torus exits 1 on all axes. The correct 1000× torus exits 0 with a padding warning. This padding estimate depends on the kernel and shape. An explicit `--axis-abs-mm` overrides both adjustments.
- Capture rejects compounds and invalid scale types. Verification requires seven unique successful cases, 14 BReps and complete three-axis measurements. The CLI handles closed pipes, oversized integers, negative zero and file replacement. SVG annotations follow the data, and tests check the SVG and recursive archive inventory.

## Local results

Linux Python 3.10.22, 3.12.16 and 3.13.5 each gave the same results.

| Check | Result per interpreter |
|---|---|
| Project unittest discovery | **52/52 passed** including 23 new regressions |
| Unmodified independent suite | **41/50 methods passed**, exit 1. Unittest counted 9 failures and 1 error, including two failed subtests in one method. |
| Evidence | **58/58** hashes and **14/14** byte-for-byte CLI replays passed. Each run retains five exits of 0 and two of 1. |

Eight independent witness methods expect the former volume reversal, decimal edge rejection, integer aliasing, two torus misclassifications, exit 120, stale chart text or coerced scales. Rejection of the invalid scale raises the reported error. The two other failed assertions in `test_derived_zero_overflow_and_unbounded_relative_error` expect exceptions for recoverable intermediate products. The finite results now correctly flag the supplied unit measurements as mismatches.

Regenerated 14 reports, their hashes and the SVG. All 44 native files match the originals, and both runs match byte-for-byte. Separate mutation checks detected a nested file and a replaced SVG.

## Unverified

FreeCAD and Part were unavailable locally. Native discovery and both verifier invocations stopped at import. The nine independent native tests, three new native tests and fresh BRep readback remain unverified. Standard-library verifier tests used a stand-in reader. The Linux line-ending simulation passed. Real Windows, other FreeCAD builds and the six hosted CI jobs remain unverified. The documented release requirements are still unmet.
