from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.storage.candidate_store import CandidateStore


def main() -> None:
    base = Path("data/candidates")
    store = CandidateStore(base, split_storage_enabled=True, legacy_mirror_write=False)
    result = store.migrate_all_candidates_to_split()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
