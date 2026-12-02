"""Generate the static assets the web app needs.

Run from the repository root:

    python scripts/build_web.py

It writes:

* ``web/spec.json``   -- columns, prompt, stop-lists and model defaults;
* ``web/samples/*.md`` -- the three regression papers;
* ``web/samples/index.json`` -- titles + expected row counts.

Everything is generated from the Python source so the browser and the server
can never disagree about the Darwin Core contract.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
SAMPLES = WEB / "samples"

sys.path.insert(0, str(ROOT))

from occurrence_parser.config import GEMINI_MODEL, LLM_MAX_CHARS  # noqa: E402
from occurrence_parser.llm.prompt import (  # noqa: E402
    COLUMN_GUIDE,
    PROMPT_VERSION,
    SYSTEM_PROMPT,
)
from occurrence_parser.schema import COLUMNS  # noqa: E402
from occurrence_parser.structural import (  # noqa: E402
    GENUS_STOPLIST,
    SPECIES_STOPLIST,
)

APP_VERSION = "2.0.0"

#: id -> (title, subtitle, source path)
SAMPLE_SOURCES = {
    "hulcr": (
        "Hulcr & Cognato 2013 — Xyleborini of New Guinea",
        "Taxonomic treatments · Examined material",
        ROOT
        / "data"
        / "hasil convert md"
        / "Hulcr & Cognato 2013 -Xyleborini of New Guinea, a taxonomic Monograph- PROOFS.md",
    ),
    "pfeiffer": (
        "Pfeiffer 2011 — Formicidae of Borneo",
        "Appendix 1 checklist",
        ROOT / "pythonOnly" / "pfeiffer" / "paper.md",
    ),
    "proszynski": (
        "Prószyński 2010 — Salticidae",
        "Species descriptions · Material examined",
        ROOT / "pythonOnly" / "proszynki" / "paper.md",
    ),
}


def _baselines() -> dict:
    path = ROOT / "tests" / "baselines.json"
    return json.loads(path.read_text(encoding="utf-8-sig"))


def build_spec() -> None:
    spec = {
        "app": "occurrence-parser",
        "version": APP_VERSION,
        "promptVersion": PROMPT_VERSION,
        "columns": list(COLUMNS),
        "columnGuide": COLUMN_GUIDE,
        "systemPrompt": SYSTEM_PROMPT,
        "defaultModel": GEMINI_MODEL,
        "maxChunkChars": LLM_MAX_CHARS,
        "genusStoplist": sorted(GENUS_STOPLIST),
        "speciesStoplist": sorted(SPECIES_STOPLIST),
    }
    target = WEB / "spec.json"
    target.write_text(
        json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"spec     {target.relative_to(ROOT)}  ({target.stat().st_size:,} bytes)")


def build_samples() -> None:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    baselines = _baselines()
    baseline_by_id = {
        "hulcr": "hulcr",
        "pfeiffer": "pfeiffer_appendix",
        "proszynski": "proszynski",
    }

    index = []
    for sample_id, (title, subtitle, source) in SAMPLE_SOURCES.items():
        if not source.exists():
            raise SystemExit(f"Sumber contoh tidak ditemukan: {source}")
        destination = SAMPLES / f"{sample_id}.md"
        shutil.copyfile(source, destination)
        baseline = baselines.get(baseline_by_id[sample_id], {})
        index.append(
            {
                "id": sample_id,
                "title": title,
                "subtitle": subtitle,
                "file": f"{sample_id}.md",
                "adapter": baseline.get("adapter", "auto"),
                "variant": baseline.get("variant"),
                "expected": baseline.get("rows"),
                "kb": round(destination.stat().st_size / 1024, 1),
            }
        )
        print(
            f"sample   {destination.relative_to(ROOT)}  "
            f"({destination.stat().st_size:,} bytes)"
        )

    (SAMPLES / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"index    {(SAMPLES / 'index.json').relative_to(ROOT)}")


def main() -> None:
    WEB.mkdir(parents=True, exist_ok=True)
    build_spec()
    build_samples()
    total = sum(path.stat().st_size for path in WEB.rglob("*") if path.is_file())
    print(f"total    web/  ({total / 1024 / 1024:.2f} MB)")


if __name__ == "__main__":
    main()
