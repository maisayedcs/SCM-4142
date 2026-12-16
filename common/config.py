import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "generated"))  # gRPC stubs

CONFIG = json.loads(Path(os.getenv("CONFIG_PATH", ROOT / "assignment-config.json")).read_text())
MAX_SEATS = CONFIG["businessRule"]["maxSeatsPerBooking"]
