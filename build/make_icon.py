"""Draws the app icon (windowsagent/assets/icon.ico + icon.png): 0.7.0 "Blob buddy", the cartoon
blob with dot eyes and a smile he picked (option B). Run once; the files are committed."""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parents[1] / "windowsagent" / "assets"
S = 1024


def blob_points(cx=512, cy=520, rx=430, ry=440, n=240):
    """A soft blob: a circle that is a little wider at the bottom and flatter on top."""
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        x, y = math.cos(t), math.sin(t)
        w = 1.0 + 0.06 * y          # wider at the bottom
        h = 1.0 - 0.04 * (y < 0)     # a touch flatter on top
        pts.append((cx + rx * x * w, cy + ry * y * h))
    return pts


def draw() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    a, b = (116, 143, 252), (151, 117, 250)  # #748ffc -> #9775fa
    for y in range(S):
        for_x = y / (S - 1)
        c = tuple(round(a[i] + (b[i] - a[i]) * for_x) for i in range(3)) + (255,)
        gd.line([(0, y), (S, y)], fill=c)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).polygon(blob_points(), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(1.5))
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)
    dark, white = (27, 30, 44, 255), (255, 255, 255, 255)
    # shine
    shine = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(shine).ellipse([250, 190, 500, 330], fill=(255, 255, 255, 70))
    img.alpha_composite(shine.filter(ImageFilter.GaussianBlur(6)))
    # cheeks
    cheeks = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    cd = ImageDraw.Draw(cheeks)
    cd.ellipse([215, 590, 315, 690], fill=(247, 131, 172, 190))
    cd.ellipse([709, 590, 809, 690], fill=(247, 131, 172, 190))
    img.alpha_composite(cheeks.filter(ImageFilter.GaussianBlur(4)))
    # eyes (big dots, so they survive at 16 px)
    for x in (380, 644):
        d.ellipse([x - 72, 440 - 72, x + 72, 440 + 72], fill=dark)
        d.ellipse([x - 18 + 18, 440 - 40, x + 22 + 18, 440], fill=white)
    # smile
    d.arc([400, 520, 624, 720], start=20, end=160, fill=dark, width=46)
    return img


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    im = draw()
    im.resize((256, 256), Image.LANCZOS).save(OUT / "icon.png")
    im.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("wrote", OUT / "icon.ico")
