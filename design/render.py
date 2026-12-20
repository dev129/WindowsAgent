"""CI only (Windows): renders design/mockups/*.html with headless Edge into PNGs.
Mockups are pictures for review, not app code."""
import subprocess
import sys
from pathlib import Path

here = Path(__file__).resolve().parent / (sys.argv[2] if len(sys.argv) > 2 else "mockups")
out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True, exist_ok=True)
build = here / "_build"
build.mkdir(exist_ok=True)
desktop = (here / "_desktop.html").read_text(encoding="utf-8")
edge = next(p for p in [Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
                        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe")] if p.exists())
for page in sorted(here.glob("[0-9]*.html")):
    html = page.read_text(encoding="utf-8").replace("<!--DESKTOP-->", desktop)
    src = build / page.name
    src.write_text(html, encoding="utf-8")
    for css in here.glob("*.css"):
        (build / css.name).write_bytes(css.read_bytes())
    png = out / ("mockup-" + page.stem + ".png")
    subprocess.run([str(edge), "--headless=new", "--hide-scrollbars", "--force-device-scale-factor=1",
                    "--window-size=1366,768", "--virtual-time-budget=2000", f"--screenshot={png}",
                    src.as_uri()], check=True, timeout=120)
    print("rendered", png.name, png.stat().st_size)
assert len(list(out.glob("mockup-*.png"))) >= 4
print("MOCKUPS OK")
