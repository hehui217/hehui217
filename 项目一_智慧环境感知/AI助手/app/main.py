# -*- coding: utf-8 -*-
"""main：打包入口——把控制权交给 integration.dashboard_ai（保持既有 GUI 行为）。"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_INTEG = os.path.join(os.path.dirname(_HERE), "integration")
for p in (_HERE, _INTEG):
    if p not in sys.path:
        sys.path.insert(0, p)

if __name__ == "__main__":
    import dashboard_ai  # noqa: E402
    dashboard_ai.main() if hasattr(dashboard_ai, "main") else None
