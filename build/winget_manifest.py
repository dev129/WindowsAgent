"""Writes the three winget manifest files for Friday (flat YAML: every key at the line start, lists in [...],
so they can be typed into GitHub's web editor without its auto-indent changing them) (not submitted anywhere by this script).
  python build/winget_manifest.py --version 0.6.0 --sha256 <setup.exe sha256> --out build/winget/manifests
Submitting them to microsoft/winget-pkgs is a public step that waits for Devansh's yes."""
from __future__ import annotations

import argparse
from pathlib import Path

ID = "Dev129.Friday"
PRODUCT_CODE = "{A2176810-681A-4760-BFA5-7280AF1347B0}_is1"
URL = "https://github.com/dev129/open-friday/releases/download/v{v}/Friday-{v}-setup.exe"  # immutable release asset (reviewer ask)
MV = "1.28.0"
HEAD = "# yaml-language-server: $schema=https://aka.ms/winget-manifest.{kind}." + MV + ".schema.json\n\n"


def files(v: str, sha: str, date: str, license_: str) -> dict[str, str]:
    return {
        f"{ID}.yaml": HEAD.format(kind="version") + f"""PackageIdentifier: {ID}
PackageVersion: {v}
DefaultLocale: en-US
ManifestType: version
ManifestVersion: {MV}
""",
        f"{ID}.installer.yaml": HEAD.format(kind="installer") + f"""PackageIdentifier: {ID}
PackageVersion: {v}
InstallerType: inno
Scope: user
InstallModes: [interactive, silent, silentWithProgress]
UpgradeBehavior: install
ProductCode: '{PRODUCT_CODE}'
ReleaseDate: {date}
AppsAndFeaturesEntries: [{{DisplayName: Friday, Publisher: dev129, ProductCode: '{PRODUCT_CODE}'}}]
InstallationMetadata: {{DefaultInstallLocation: '%LOCALAPPDATA%\\Programs\\Friday'}}
Installers: [{{Architecture: x64, InstallerUrl: '{URL.format(v=v)}', InstallerSha256: {sha.upper()}}}]
ManifestType: installer
ManifestVersion: {MV}
""",
        f"{ID}.locale.en-US.yaml": HEAD.format(kind="defaultLocale") + f"""PackageIdentifier: {ID}
PackageVersion: {v}
PackageLocale: en-US
Publisher: dev129
PublisherUrl: https://github.com/dev129
PublisherSupportUrl: https://github.com/dev129/open-friday/issues
PrivacyUrl: https://dev129.github.io/open-friday/privacy.html
PackageName: Friday
PackageUrl: https://github.com/dev129/open-friday
License: {license_}
LicenseUrl: https://github.com/dev129/open-friday/blob/main/LICENSE
ShortDescription: Hinglish voice assistant that works your Windows laptop (Gemini).
Description: Friday listens in Hinglish, opens and arranges apps, reads and fills pages, manages Google Calendar and reminders, and asks before anything risky. Logins, passwords, OTPs and payments always stay with you.
Tags: [assistant, voice, hinglish, gemini, automation]
ManifestType: defaultLocale
ManifestVersion: {MV}
""",
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True)
    ap.add_argument("--sha256", required=True)
    ap.add_argument("--date", default="2026-12-20")
    ap.add_argument("--license", default="MIT")
    ap.add_argument("--out", default="build/winget/manifests")
    a = ap.parse_args()
    d = Path(a.out) / "d" / "Dev129" / "Friday" / a.version
    d.mkdir(parents=True, exist_ok=True)
    for name, text in files(a.version, a.sha256, a.date, a.license).items():
        (d / name).write_text(text, "utf-8", newline="\n")
    print(d)


if __name__ == "__main__":
    main()
