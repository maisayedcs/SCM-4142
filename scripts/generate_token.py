"""Usage: python scripts/generate_token.py admin|user [ttlSeconds]   (needs JWT_SECRET)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.auth import create_token  # noqa: E402

if len(sys.argv) < 2 or sys.argv[1] not in ("admin", "user"):
    sys.exit(__doc__)
print(create_token(sys.argv[1], subject=f"demo-{sys.argv[1]}",
                   ttl=int(sys.argv[2]) if len(sys.argv) > 2 else 3600))
