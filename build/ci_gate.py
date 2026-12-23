"""Tells CI whether a release test can run yet, so pushes made mid-release don't send failure mails.
  python build/ci_gate.py update     -> ready when the served update (staging, else latest.json) is this repo's VERSION
  python build/ci_gate.py installer  -> ready when dist/Friday-<VERSION>-portable.zip exists
Prints ready=true/false (for $GITHUB_OUTPUT) and why."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def version() -> str:
    for line in (ROOT / "windowsagent" / "__init__.py").read_text(encoding="utf-8").splitlines():
        if line.startswith("VERSION"):
            return line.split("=", 1)[1].strip().strip("\"'")
    raise SystemExit("VERSION not found")


def check(kind: str) -> tuple[bool, str]:
    v = version()
    if kind == "installer":
        z = ROOT / "dist" / f"Friday-{v}-portable.zip"
        return z.exists(), f"{z.name} {'found' if z.exists() else 'not built yet'}"
    for name in ("staging-latest.json", "latest.json"):
        p = ROOT / "dist" / name
        if p.exists():
            served = json.loads(p.read_text(encoding="utf-8")).get("version", "")
            return served == v, f"{name} serves {served}, code is {v}"
    return False, "no latest.json"


if __name__ == "__main__":
    ok, why = check(sys.argv[1] if len(sys.argv) > 1 else "update")
    print(f"{'READY' if ok else 'SKIPPED'}: {why}")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"ready={'true' if ok else 'false'}\n")
