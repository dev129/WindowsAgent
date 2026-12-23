"""Optional add-ons downloaded only when he turns a feature on (0.9: Voice ID needs numpy,
onnxruntime and the WeSpeaker model, about 56 MB). Every file has a pinned size and SHA-256 and is
refused if either differs. Wheels are unzipped into %APPDATA%\\Friday\\extras\\site; nothing runs
while installing."""
from __future__ import annotations

import hashlib
import shutil
import sys
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class Extra:
    name: str
    url: str
    sha256: str
    size: int
    kind: str  # "wheel" (unzipped into site/) or "file" (kept in models/)


VOICE_ID = (
    Extra("numpy-2.5.5-cp313-cp313-win_amd64.whl",
          "https://files.pythonhosted.org/packages/45/74/bb9161943fb65caf24e4bb04c788f5c7815e6cb78ac595e7f46781033c82/"
          "numpy-2.5.5-cp313-cp313-win_amd64.whl",
          "e0608d1585557b68dcb6a70a41654f7536567960afad79d91752d2863b242b68", 12573354, "wheel"),
    Extra("onnxruntime-1.32.0-cp313-cp313-win_amd64.whl",
          "https://files.pythonhosted.org/packages/6f/ee/a776ccc71ba54de3739c20c7c815d9695c55db1d08e2b3c621452676c23f/"
          "onnxruntime-1.32.0-cp313-cp313-win_amd64.whl",
          "c7f9aa98036ba2a47aa041a4a8c6d0a1f7bfe1bde44c131dcd15ce334f2f148d", 16697937, "wheel"),
    # WeSpeaker ResNet34-LM (VoxCeleb2), CC-BY-4.0, https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM
    Extra("voxceleb_resnet34_LM.onnx",
          "https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM/resolve/main/voxceleb_resnet34_LM.onnx",
          "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068", 26530309, "file"),
)


class ExtraError(Exception):
    pass


def root(app: Path) -> Path:
    return app / "extras"


def site_dir(app: Path) -> Path:
    return root(app) / "site"


def model_path(app: Path, name: str) -> Path:
    return root(app) / "models" / name


def _marker(app: Path, e: Extra) -> Path:
    return root(app) / "ok" / (e.sha256[:16] + ".ok")


def installed(app: Path, items=VOICE_ID) -> bool:
    return all(_marker(app, e).exists() for e in items)


def activate(app: Path) -> None:
    """Puts the extras folder on sys.path (once)."""
    s = str(site_dir(app))
    if site_dir(app).is_dir() and s not in sys.path:
        sys.path.append(s)


def _download(url: str, dest: Path, size: int, progress: Callable[[int, int], None]) -> None:
    r = urllib.request.Request(url, headers={"user-agent": "Friday"})
    with urllib.request.urlopen(r, timeout=60) as resp, open(dest, "wb") as f:
        got = 0
        while True:
            chunk = resp.read(1 << 16)
            if not chunk:
                break
            got += len(chunk)
            if got > size:
                raise ExtraError(f"{dest.name}: bigger than expected")
            f.write(chunk)
            progress(got, size)


def install(app: Path, items=VOICE_ID, progress: Callable[[str, int, int], None] = lambda n, a, b: None,
            fetch: Callable = _download) -> None:
    base = root(app)
    tmp = base / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    for e in items:
        if _marker(app, e).exists():
            continue
        if e.sha256 == "MODEL_SHA256":
            raise ExtraError("model checksum not pinned yet")
        part = tmp / (e.name + ".part")
        fetch(e.url, part, e.size, lambda a, b, n=e.name: progress(n, a, b))
        data = part.read_bytes()
        if len(data) != e.size or hashlib.sha256(data).hexdigest() != e.sha256:
            part.unlink(missing_ok=True)
            raise ExtraError(f"{e.name}: checksum mismatch, not installed")
        if e.kind == "wheel":
            with zipfile.ZipFile(part) as z:
                for n in z.namelist():
                    if n.startswith("/") or ".." in Path(n).parts:
                        raise ExtraError(f"{e.name}: bad path inside")
                z.extractall(site_dir(app))
        else:
            dest = model_path(app, e.name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(part), dest)
        part.unlink(missing_ok=True)
        _marker(app, e).parent.mkdir(parents=True, exist_ok=True)
        _marker(app, e).write_text(e.name, "utf-8")
    shutil.rmtree(tmp, ignore_errors=True)


def remove(app: Path) -> None:
    shutil.rmtree(root(app), ignore_errors=True)
