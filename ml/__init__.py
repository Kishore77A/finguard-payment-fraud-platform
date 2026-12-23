"""ML code for FinGuard.

Importing this package puts backend/ on sys.path, so training and serving can share
backend/app/fraud/features.py.
"""
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
