"""Headless smoke test for the deterministic pipeline.

Runs the three bundled papers through :func:`occurrence_parser.pipeline.run_pipeline`
and compares the row counts with ``tests/baselines.json``.  It needs no server,
no browser and no network.

    python scripts/smoke_pipeline.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from occurrence_parser.pipeline import run_pipeline  # noqa: E402
from occurrence_parser.registry import detect_adapters  # noqa: E402

BASELINES = json.loads(
    (ROOT / "tests" / "baselines.json").read_text(encoding="utf-8-sig")
)


def main() -> int:
    failures = 0

    for case_id in sorted(BASELINES):
        case = BASELINES[case_id]
        source = ROOT / case["source"]
        if not source.exists():
            print(f"{case_id:<18} MISSING  {case['source']}")
            failures += 1
            continue

        markdown = source.read_text(encoding="utf-8-sig")
        detected = detect_adapters(markdown)
        top = detected[0][0].adapter_id if detected else "none"
        result = run_pipeline(markdown, source_name=source.name)

        expected = int(case["rows"])
        actual = len(result.records)
        ok = actual == expected and result.adapter_id == case["adapter"]
        if not ok:
            failures += 1

        print(
            f"{case_id:<18} rows={actual:<5} expected={expected:<5} "
            f"adapter={result.adapter_id:<11} top={top:<11} "
            f"{'ok' if ok else 'FAIL'}"
        )

    if failures:
        print(f"\n{failures} kasus gagal.")
        return 1
    print("\nSemua baseline cocok.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
