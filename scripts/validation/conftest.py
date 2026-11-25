"""Make scripts/validation importable so tests can `from compare_lib import *`."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
