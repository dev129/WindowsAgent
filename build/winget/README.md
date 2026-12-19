# winget (prepared, not submitted)

`manifests/d/Dev129/Rovy/0.6.0/` passed `winget validate` and winget's JSON schemas on Windows CI (installer.yml).
The SHA-256 is of the installer built on CI; a publish build makes a new installer, so the hash is written again then.

To go live (only after Devansh says yes, because it is public):
1. Build `Rovy-0.6.0-setup.exe` (installer.yml) and put it at `dist/Rovy-0.6.0-setup.exe` in this public repo.
2. Regenerate the manifests with its SHA-256 and open a pull request to microsoft/winget-pkgs.
3. After Microsoft merges it: `winget install Dev129.Rovy`, later `winget upgrade --all`.

Open choices for him: License (now "Proprietary" because the repo has no licence file), and whether the
public Publisher name stays "dev129".
