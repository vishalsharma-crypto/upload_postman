#!/usr/bin/env python3
"""Generate MongoDB bulkWrite script from output/file.txt."""

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_INPUT = ROOT / "output" / "file.txt"

PATTERN = re.compile(r"^(.+?)_(.+?)\.mp4_(male|female)\.mp4$")
GENDER_MAP = {"male": "m", "female": "f"}


def load_entries(input_path: Path) -> list[dict]:
    return json.loads(input_path.read_text(encoding="utf-8"))


def build_ops(entries: list[dict], gender: str | None) -> list[dict]:
    ops = []
    for entry in entries:
        match = PATTERN.match(entry["file"])
        if not match or not entry.get("files"):
            continue
        file_gender = match.group(3)
        if gender and file_gender != gender:
            continue
        creator_name, voice_id = match.group(1), match.group(2)
        uploaded = entry["files"][0]
        ops.append(
            {
                "creator_name": creator_name,
                "gender": GENDER_MAP[file_gender],
                "voice_id": voice_id,
                "preview_url": uploaded["url"],
                "thumbnail": uploaded["thumbnail_url"],
            }
        )
    return ops


def write_bulk_script(ops: list[dict], output_path: Path, label: str) -> None:
    lines = [
        f"// {label} avatar updates — replace your_collection_name with your actual collection.",
        "// Run in mongosh: load('mongo_updates_female.js')",
        "",
        "db.your_collection_name.bulkWrite([",
    ]
    for index, op in enumerate(ops):
        comma = "," if index < len(ops) - 1 else ""
        lines.append(
            "  { updateOne: {"
            f" filter: {{ creator_name: {json.dumps(op['creator_name'])}, gender: {json.dumps(op['gender'])}, type: 'avatar' }},"
            " update: { $set: {"
            f" voice_id: {json.dumps(op['voice_id'])},"
            f" preview_url: {json.dumps(op['preview_url'])},"
            f" thumbnail: {json.dumps(op['thumbnail'])},"
            " updated_at: new Date().toISOString()"
            " } } } }"
            f"{comma}"
        )
    lines.append("]);")
    lines.append("")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate MongoDB update scripts from upload output.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="Upload output JSON file.")
    parser.add_argument(
        "--gender",
        choices=("male", "female"),
        help="Only include uploads for this gender.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Output .js file (default: output/mongo_updates.js or mongo_updates_female.js).",
    )
    args = parser.parse_args()

    if args.output is None:
        suffix = f"_{args.gender}" if args.gender else ""
        args.output = ROOT / "output" / f"mongo_updates{suffix}.js"

    entries = load_entries(args.input)
    ops = build_ops(entries, args.gender)
    if not ops:
        raise SystemExit(f"No matching entries found in {args.input}")

    label = args.gender.capitalize() if args.gender else "All"
    write_bulk_script(ops, args.output, label)
    print(f"Generated {len(ops)} {args.gender or 'total'} updates -> {args.output}")


if __name__ == "__main__":
    main()
