"""Draw the brand icon (a bell on a rounded square) with Pillow.

Usage: python scripts/make_icon.py
Writes custom_components/home_alerts/brand/icon.png (256) and icon@2x.png (512).
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
BRAND = ROOT / "custom_components/home_alerts/brand"


def draw(size: int) -> Image.Image:
    s = size / 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=int(110 * s), fill=(3, 169, 244))
    white = (255, 255, 255)
    # Bell body.
    d.pieslice([136 * s, 96 * s, 376 * s, 336 * s], 180, 360, fill=white)
    d.polygon(
        [(136 * s, 216 * s), (376 * s, 216 * s), (412 * s, 362 * s), (100 * s, 362 * s)],
        fill=white,
    )
    d.rounded_rectangle([88 * s, 352 * s, 424 * s, 388 * s], radius=int(18 * s), fill=white)
    # Clapper and top knob.
    d.ellipse([220 * s, 392 * s, 292 * s, 452 * s], fill=white)
    d.ellipse([236 * s, 70 * s, 276 * s, 110 * s], fill=white)
    # Alert dot.
    d.ellipse(
        [340 * s, 64 * s, 444 * s, 168 * s], fill=(255, 152, 0), outline=white, width=int(14 * s)
    )
    return img


def main() -> None:
    BRAND.mkdir(parents=True, exist_ok=True)
    draw(256).save(BRAND / "icon.png")
    draw(512).save(BRAND / "icon@2x.png")
    print("Wrote", BRAND)


if __name__ == "__main__":
    main()
