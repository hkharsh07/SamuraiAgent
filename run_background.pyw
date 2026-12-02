"""Double-click launcher for Windows: no console window, chat window open.

.pyw files are launched with pythonw.exe automatically, so no console appears.
"""
import runpy
import sys

if "--chat" not in sys.argv:
    sys.argv.append("--chat")

runpy.run_module("main", run_name="__main__")
