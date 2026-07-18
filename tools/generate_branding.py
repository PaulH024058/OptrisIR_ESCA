# © 2026 Paul Hiret
# tools/generate_branding.py
# -----------------------------------------------------------------------------
# Regenerates icon.ico and splash_bg.png from code (Pillow), so the app's
# branding is reproducible/editable instead of a black-box binary asset.
#
# Design: a simplified version of the original concentric-ring "lens" mark --
# down to 2 bold rings + a solid center dot -- recolored from the original
# rainbow gradient to the app's flat-UI accent blue, so it (a) stays legible
# at 16x16 taskbar size and (b) matches main.py's build_qss() color language.
#
# Run manually whenever the mark needs a tweak:
#   python tools/generate_branding.py
# -----------------------------------------------------------------------------
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

BASE_DIR = Path(__file__).resolve().parent.parent

ACCENT = (0, 120, 215)          # #0078d7 -- same accent as build_qss() in main.py
ACCENT_DARK = (10, 61, 102)     # #0a3d66 -- darker shade for the outer ring
ACCENT_LIGHT = (102, 194, 255)  # #66c2ff -- lighter shade for the center glint
CARD_BG = (18, 22, 28)          # near-black, matches the dark theme's card feel


def _font(size: int, bold: bool = False):
    name = "segoeuib.ttf" if bold else "segoeui.ttf"
    for candidate in (Path("C:/Windows/Fonts") / name, Path("C:/Windows/Fonts/arialbd.ttf")):
        if candidate.exists():
            try:
                return ImageFont.truetype(str(candidate), size)
            except Exception:
                continue
    return ImageFont.load_default()


def draw_mark(size: int, transparent: bool) -> Image.Image:
    """The simplified ring mark, drawn at `size`x`size`."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0) if transparent else CARD_BG + (255,))
    d = ImageDraw.Draw(img)
    c = size / 2

    ring_w = max(2, round(size * 0.068))
    r_outer = size * 0.42
    r_mid = size * 0.29
    r_center = size * 0.145

    def bbox(r):
        return (c - r, c - r, c + r, c + r)

    d.ellipse(bbox(r_outer), outline=ACCENT_DARK + (255,), width=ring_w)
    d.ellipse(bbox(r_mid), outline=ACCENT + (255,), width=ring_w)
    d.ellipse(bbox(r_center), fill=ACCENT_LIGHT + (255,))

    # subtle glossy highlight on the center dot (small offset solid ellipse --
    # drawn fully opaque since ImageDraw doesn't alpha-blend onto RGBA pixels,
    # it just overwrites them, so a semi-transparent fill here would let the
    # background show through as an ugly gray instead of a clean highlight)
    glint_r = r_center * 0.4
    gx, gy = c - r_center * 0.32, c - r_center * 0.32
    d.ellipse((gx - glint_r, gy - glint_r, gx + glint_r, gy + glint_r), fill=(214, 236, 255, 255))

    return img


def make_icon(out_path: Path):
    master = draw_mark(1024, transparent=True)
    sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    master.save(out_path, format="ICO", sizes=sizes)
    print(f"wrote {out_path} ({', '.join(f'{w}x{h}' for w, h in sizes)})")


def make_splash(out_path: Path):
    W, H = 480, 620
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    # rounded card background
    card = Image.new("RGBA", (W, H), CARD_BG + (255,))
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), radius=28, fill=255)
    img.paste(card, (0, 0), mask)

    mark = draw_mark(220, transparent=True)
    img.paste(mark, ((W - 220) // 2, 70), mark)

    d = ImageDraw.Draw(img)
    title_font = _font(34, bold=True)
    subtitle_font = _font(15)

    title = "OptrisIR: ESCA"
    tw = d.textlength(title, font=title_font)
    d.text(((W - tw) / 2, 330), title, font=title_font, fill=(240, 240, 240, 255))

    subtitle = "Infrared Camera Control  —  University of Basel"
    sw = d.textlength(subtitle, font=subtitle_font)
    d.text(((W - sw) / 2, 378), subtitle, font=subtitle_font, fill=(150, 158, 168, 255))

    # Reserved blank area (y ~ 470-590) is left for the app's own live
    # QProgressBar + status label overlay -- not baked into this image.

    img.save(out_path)
    print(f"wrote {out_path} ({W}x{H}, {470}-{590}px reserved for progress bar overlay)")


if __name__ == "__main__":
    make_icon(BASE_DIR / "icon.ico")
    make_splash(BASE_DIR / "splash_bg.png")
