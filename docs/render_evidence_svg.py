"""Rebuild the static comparison from archived native measurements."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scale_audit import audit, product, read_pair

PAIR = ROOT / "evidence/native-run-1/torus_negative_2p5x.json"
OUTPUT = ROOT / "docs/scale-comparison.svg"


def render(doc):
    report = audit(doc)
    requested = report["requested_scale"]
    actual = [a / b for a, b in zip(doc["after"]["extents_mm"], doc["before"]["extents_mm"], strict=True)]
    volume = doc["after"]["volume_mm3"] / doc["before"]["volume_mm3"]
    expected = float(product(*requested))
    volume_ok = report["volume_mm3"]["matches"]
    status = "AGREES" if volume_ok else "DIFFERS"
    color = "#8ae0c1" if volume_ok else "#ef9364"
    axes = "differ" if report["axis_mismatches"] else "agree"
    title = f"Volume {status.lower()}. Axes {axes}."
    factors = ", ".join(f"{s:g}" for s in requested)
    ratios = ", ".join(f"{s:.3f}" for s in actual)
    unit = min(240, 800 / max(*requested, *actual))

    lines = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="600" viewBox="0 0 1100 600" role="img" aria-labelledby="title desc">',
        f'<title id="title">{title}</title>',
        f'<desc id="desc">FreeCAD torus. Requested axis ratios {factors}, measured ratios {ratios}. Volume ratio {volume:.3f}, expected {expected:.3f}.</desc>',
        '<rect width="1100" height="600" rx="28" fill="#101823"/>',
        '<g font-family="system-ui,Segoe UI,Arial,sans-serif">',
        '<text x="54" y="58" font-size="19" font-weight="700" fill="#78d7bc">NATIVE FREECAD WITNESS · ISSUE #35168</text>',
        f'<text x="54" y="115" font-size="44" font-weight="750" fill="#f4f7fa">{title}</text>',
        f'<text x="54" y="152" font-size="20" fill="#aabacb">Torus, −180° to 180° tube section · requested scale ({factors})</text>',
        '<rect x="54" y="180" width="992" height="78" rx="14" fill="#172b30" stroke="#326056"/>',
        '<text x="79" y="211" font-size="17" fill="#91d3bf">VOLUME RATIO</text>',
        f'<text x="79" y="240" font-size="26" font-weight="700" fill="{color}">{volume:.3f}× measured / {expected:.3f}× expected</text>',
        f'<text x="846" y="228" font-size="20" font-weight="700" fill="{color}">{status}</text>',
        '<rect x="56" y="280" width="16" height="16" rx="3" fill="#568bd7"/><text x="82" y="294" font-size="18" fill="#d6e2ee">Requested ratio</text>',
        '<rect x="276" y="280" width="16" height="16" rx="3" fill="#ef9364"/><text x="302" y="294" font-size="18" fill="#d6e2ee">Measured ratio</text>',
    ]
    for i, (axis, e, a) in enumerate(zip("XYZ", requested, actual, strict=True)):
        y = 325 + i * 66
        lines.append(f'<text x="65" y="{y+23}" font-size="24" font-weight="700" fill="#eef4fa">{axis}</text>')
        for dy, ratio, fill in [(0, e, "#568bd7"), (26, a, "#ef9364")]:
            width = ratio * unit
            lines.append(f'<rect x="120" y="{y+dy}" width="{width:.3f}" height="20" rx="5" fill="{fill}"/>')
            lines.append(f'<text x="{135+width:.3f}" y="{y+dy+16}" font-size="16" fill="#e2eaf3">{ratio:.3f}×</text>')
    lines.extend([
        '<text x="54" y="565" font-size="17" fill="#aabacb">FreeCAD · optimal bounding-box extents · archived synthetic solid · default tolerances</text>',
        '</g></svg>',
    ])
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    _, pair = read_pair(PAIR)
    OUTPUT.write_text(render(pair), encoding="utf-8", newline="\n")
