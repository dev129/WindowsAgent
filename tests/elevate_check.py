"""CI only (Windows): the real admin path. GitHub's Windows runners run as admin with no UAC prompt,
so ShellExecuteEx "runas" goes straight through; on his laptop Windows shows its own prompt here.
Checks: a command runs elevated and its output comes back; a delete goes to the Recycle Bin (not gone
for good); a blocked command never reaches Windows."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from windowsagent import sysaccess as SA  # noqa: E402

work = Path(tempfile.mkdtemp(prefix="rovy-elev-"))
el = SA.Elevated(work / "elevated")

r = el.run_command("Write-Output 'hi from admin'; "
                   "([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent())"
                   ".IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)", "powershell", timeout=60)
print("PS:", r.ok, r.code, r.cancelled, r.error, repr(r.output.strip()))
assert r.ok and "hi from admin" in r.output and "True" in r.output, "elevated PowerShell failed"

r = el.run_command("echo hi from cmd & exit /b 3", "cmd", timeout=60)
print("CMD:", r.ok, r.code, repr(r.output.strip()))
assert r.code == 3 and "hi from cmd" in r.output, "cmd exit code / output wrong"

victim = work / "naya folder" / "purani file's.zip"
victim.parent.mkdir(parents=True)
victim.write_bytes(b"z" * 4096)
ok, problems = SA.plan_delete([str(victim)])
assert ok == [str(victim)], problems
r = el.delete(ok, timeout=60)
print("DELETE:", r.ok, r.code, repr(r.output.strip()), SA.summarize_delete(r.output))
assert r.ok and SA.summarize_delete(r.output)[0] == 1 and not victim.exists(), "delete failed"

# it is in the Recycle Bin (the shell's view of it)
r = el.run_command("(New-Object -ComObject Shell.Application).NameSpace(10).Items() | "
                   "Where-Object { $_.Name -like 'purani file*' } | Select-Object -First 1 -ExpandProperty Name",
                   "powershell", timeout=60)
print("BIN:", repr(r.output.strip()))
assert "purani file" in r.output, "not in the Recycle Bin"

assert SA.blocked_reason("Set-MpPreference -DisableRealtimeMonitoring $true")
assert not list((work / "elevated").glob("job-*")), "job files left behind"
print("ELEVATE OK")
