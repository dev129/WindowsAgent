"""CI only: the speaker peak meter's COM calls work on Windows (a runner may have no audio device;
then it must fail quietly, which is what Rovy relies on)."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from windowsagent import audiometer as AM  # noqa: E402

try:
    import comtypes
    comtypes.CoInitialize()
    m = AM._make_meter()
    print("METER OK peak", m.GetPeakValue())
except Exception as e:  # noqa: BLE001
    print("METER no device / error (Rovy then skips the video check):", type(e).__name__, e)
om = AM.OutputMeter()
om.start()
time.sleep(1.2)
om.stop()
print("sampler peaks", list(om.peaks), "error", om.error or "-", "playing", om.playing())
print("METER CHECK DONE")
