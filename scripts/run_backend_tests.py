"""Run the offline application and CIF validation suites from any working directory."""
import os
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    os.environ["MONGO_URL"] = "invalid://offline"
    sys.exit(pytest.main(["tests", "scripts/validation/tests", *sys.argv[1:]]))
