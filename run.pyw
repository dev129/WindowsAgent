# Starts WindowsAgent with the bundled Python (pythonw.exe run.pyw = no console window).
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from windowsagent.gui import main  # noqa: E402

main()
