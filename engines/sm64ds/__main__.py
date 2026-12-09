"""python -IB <backend>/sm64ds --rom ROM.nds --output data.sm64ds"""
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sm64ds.core import main  # noqa: E402

sys.exit(main())
