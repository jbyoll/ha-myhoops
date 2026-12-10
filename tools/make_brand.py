"""Draw the integration's brand images (original artwork, no PlayHQ marks).

A navy rounded tile with an orange basketball. Draws at 4x and downsamples
with LANCZOS for clean edges.

Usage: python tools/make_brand.py custom_components/myhoops/brand
Writes icon.png (256), icon@2x.png (512) and the same pictures as logo.png /
logo@2x.png (Home Assistant accepts square logos of these sizes).
"""

import os
import sys

from PIL import Image, ImageDraw

OUT = sys.argv[1]
SS = 4  # supersampling factor

TILE = (23, 37, 84)        # navy tile
BALL = (249, 115, 22)      # orange ball
SEAM = (23, 37, 84)        # the ball's seams, same navy as the tile


def draw_icon(px: int) -> Image.Image:
    """Return the icon at ``px`` pixels square."""
    size = px * SS
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    u = size / 100  # work in a 100x100 grid
    width = int(3.2 * u)

    # Tile, then the ball in the middle of it.
    d.rounded_rectangle([4 * u, 4 * u, 96 * u, 96 * u], radius=20 * u, fill=TILE)
    ball = [20 * u, 20 * u, 80 * u, 80 * u]
    d.ellipse(ball, fill=BALL)

    # Seams. They are drawn on a separate layer and then cut to the ball's
    # shape, so the curved ones can run past the edge without showing.
    seams = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    s = ImageDraw.Draw(seams)
    s.line([50 * u, 20 * u, 50 * u, 80 * u], fill=SEAM, width=width)   # upright
    s.line([20 * u, 50 * u, 80 * u, 50 * u], fill=SEAM, width=width)   # across
    # Two side seams: arcs of big circles centred left and right of the ball.
    s.ellipse([-22 * u, 14 * u, 36 * u, 86 * u], outline=SEAM, width=width)
    s.ellipse([64 * u, 14 * u, 122 * u, 86 * u], outline=SEAM, width=width)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse(ball, fill=255)
    im.paste(seams, (0, 0), Image.composite(seams.getchannel("A"), mask, mask))

    return im.resize((px, px), Image.LANCZOS)


os.makedirs(OUT, exist_ok=True)
for name, px in (("icon", 256), ("icon@2x", 512), ("logo", 256), ("logo@2x", 512)):
    draw_icon(px).save(os.path.join(OUT, f"{name}.png"))
    print("wrote", name, px)
