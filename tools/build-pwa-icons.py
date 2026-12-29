"""Rebuild public launcher artwork from mark.svg (maintainers only: Inkscape and Pillow).

The deployed renderer needs only Python's standard library. The source-only
release manifest already ships Python modules and never needs to allow user PNGs.
"""

import base64
import io
import subprocess
import tempfile
import textwrap
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
MARK = ROOT / "portion/web/mark.svg"


def main():
    source = MARK.read_text()
    out = [
        '"""Generated brand assets; regenerate with tools/build-pwa-icons.py."""',
        "",
        "from base64 import b64decode",
        "",
        "ICONS = {",
    ]
    with tempfile.TemporaryDirectory() as tmp:
        for name, size in (("icon-180", 180), ("icon-192", 192), ("icon-512", 512), ("maskable-512", 512)):
            art = source
            if name.startswith("maskable"):
                # Transparent rounded corners give way to a full-bleed tile;
                # all strokes fit inside the adaptive icon safe area.
                art = art.replace('rx="14"', 'rx="0"').replace(
                    "<g fill=", '<g transform="translate(6 6) scale(.75)" fill='
                )
            svg, png = Path(tmp) / "art.svg", Path(tmp) / "art.png"
            svg.write_text(art)
            subprocess.run(
                ["inkscape", str(svg), "--export-width", str(size), "--export-filename", str(png)],
                check=True,
            )
            with Image.open(png) as im:
                buf = io.BytesIO()
                im.convert("RGBA").quantize(colors=48, dither=Image.Dither.NONE).save(
                    buf, "PNG", optimize=True
                )
            encoded = base64.b64encode(buf.getvalue()).decode("ascii")
            out.extend(
                [
                    f'    "{name}": b64decode(',
                    *(f'        "{part}"' for part in textwrap.wrap(encoded, 88)),
                    "    ),",
                ]
            )
    out.append("}")
    (ROOT / "portion/pwa_icons.py").write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
