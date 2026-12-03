"""Write every shared model to schemas/<name>.schema.json.

Run from the repository root:  python -m ideagate_common.export_schemas
CI runs it with --check to fail if the committed files are out of date.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ideagate_common.schemas import EXPORTED_MODELS


def render_all() -> dict[str, str]:
    return {
        f"{name}.schema.json": json.dumps(model.model_json_schema(), indent=2) + "\n"
        for name, model in EXPORTED_MODELS.items()
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="schemas")
    parser.add_argument("--check", action="store_true", help="fail if files differ")
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(exist_ok=True)
    stale = []
    for filename, content in render_all().items():
        path = out / filename
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                stale.append(filename)
        else:
            path.write_text(content, encoding="utf-8", newline="\n")

    if stale:
        print("Out-of-date schema files (run export_schemas):", ", ".join(stale))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
