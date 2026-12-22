#!/usr/bin/env python3
"""Test-only stand-in for handoff_tool.py (v3.2 fix scenarios): runs handoff_tool_real.py next to it, except that
`apply-decision` fails ONCE (a mechanical failure) while the file named by $FAIL_APPLY_FLAG exists (it is removed).
Imported as a module (fake_handoff.py does `from handoff_tool import …`), it re-exports the real tool."""
import os
import runpy
import sys

REAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "handoff_tool_real.py")
if __name__ == "__main__":
    flag = os.environ.get("FAIL_APPLY_FLAG", "")
    if flag and os.path.exists(flag) and "apply-decision" in sys.argv[1:]:
        os.unlink(flag)
        sys.stdout.write('{"error": "injected mechanical failure (test)", "cmd": "apply-decision"}\n')
        sys.exit(3)
    sys.argv[0] = REAL
    runpy.run_path(REAL, run_name="__main__")
else:
    globals().update({k: v for k, v in runpy.run_path(REAL).items() if not k.startswith("__")})
