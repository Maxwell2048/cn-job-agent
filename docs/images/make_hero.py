"""Compose docs/images/hero.png from the demo screenshots in this folder.

Three real pages of the public demo, layered like windows on a desk. The demo notice band is cut out
of each screenshot (the README says they are demo screenshots). Run from the repository root:

    py -3 docs/images/make_hero.py      # needs Pillow
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).parent
BG = (236, 236, 231)
SCALE = 2          # draw at 2x, then downsample for smooth edges


def page(name, height):
    """The screenshot without the demo notice band (y 70-160), cut to `height` pixels."""
    shot = Image.open(HERE / f"{name}.png").convert("RGB")
    bar, body = shot.crop((0, 0, shot.width, 56)), shot.crop((0, 162, shot.width, 162 + height - 56))
    out = Image.new("RGB", (shot.width, height), (246, 246, 243))
    out.paste(bar, (0, 0))
    out.paste(body, (0, 56))
    return out


def window(img, width):
    """Scale to `width`, round the corners and add a hairline border."""
    img = img.resize((width * SCALE, round(img.height * width / img.width) * SCALE), Image.LANCZOS)
    radius = 14 * SCALE
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius, fill=255)
    framed = Image.new("RGBA", img.size)
    framed.paste(img, (0, 0), mask)
    ImageDraw.Draw(framed).rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius,
                                             outline=(214, 214, 208, 255), width=2 * SCALE)
    return framed


def place(canvas, win, x, y):
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((x, y + 18 * SCALE, x + win.width, y + win.height + 18 * SCALE),
                                             14 * SCALE, fill=(30, 30, 25, 46))
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(26 * SCALE)))
    canvas.alpha_composite(win, (x, y))


def main():
    w, h = 1600, 900
    canvas = Image.new("RGBA", (w * SCALE, h * SCALE), BG + (255,))
    place(canvas, window(page("overview", 1000), 880), 60 * SCALE, 60 * SCALE)
    place(canvas, window(page("run", 1000), 820), 720 * SCALE, 40 * SCALE)
    place(canvas, window(page("posting", 1100), 900), 350 * SCALE, 300 * SCALE)
    canvas.convert("RGB").resize((w, h), Image.LANCZOS).save(HERE / "hero.png", optimize=True)


if __name__ == "__main__":
    main()
