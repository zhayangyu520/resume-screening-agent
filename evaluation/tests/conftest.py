import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT / "backend", ROOT):
    value = str(path)
    if value not in sys.path:
        sys.path.insert(0, value)
