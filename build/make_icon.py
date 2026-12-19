"""Draws the app icon (windowsagent/assets/icon.ico + icon.png). Run once; the files are committed."""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "windowsagent" / "assets"
S = 1024


def draw() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    grad = Image.new("RGBA", (S, S))
    top, bottom = (79, 70, 229), (14, 165, 233)  # indigo -> sky
    for y in range(S):
        f = y / (S - 1)
        c = tuple(round(top[i] + (bottom[i] - top[i]) * f) for i in range(3)) + (255,)
        ImageDraw.Draw(grad).line([(0, y), (S, y)], fill=c)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([40, 40, S - 40, S - 40], radius=230, fill=255)
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)
    white = (255, 255, 255, 255)
    # microphone
    d.rounded_rectangle([392, 190, 632, 600], radius=120, fill=white)
    d.arc([300, 380, 724, 740], start=0, end=180, fill=white, width=56)
    d.rectangle([484, 735, 540, 840], fill=white)
    d.rounded_rectangle([370, 820, 654, 872], radius=26, fill=white)
    # sound waves around the mic head
    for i, r in enumerate((250, 330)):
        box = [512 - r, 400 - r, 512 + r, 400 + r]
        a = (255, 255, 255, 220 - i * 80)
        d.arc(box, start=155, end=205, fill=a, width=34)
        d.arc(box, start=-25, end=25, fill=a, width=34)
    return img


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    im = draw()
    im.resize((256, 256), Image.LANCZOS).save(OUT / "icon.png")
    im.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("wrote", OUT / "icon.ico")
