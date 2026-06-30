#!/usr/bin/env python3
"""Generate MongoDB bulkWrite script to update avatar thumbnails by creator_name."""

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_INPUT = ROOT / "output1" / "responses.json"
DEFAULT_OUTPUT = ROOT / "output1" / "mongo_thumbnail_updates.js"


def load_entries(input_path: Path) -> list[dict]:
    data = json.loads(input_path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and "results" in data:
        entries = []
        for result in data["results"]:
            response = result.get("response") or {}
            files = response.get("files") if isinstance(response, dict) else None
            entries.append({
                "file": result["file"],
                "success": result.get("success", False),
                "files": files,
            })
        return entries
    raise SystemExit(f"Unrecognized input format in {input_path}")


def thumbnail_url_from_entry(entry: dict) -> str | None:
    files = entry.get("files")
    if not files:
        return None
    uploaded = files[0]
    # Image uploads return url only (no thumbnail_url); videos return thumbnail_url.
    return uploaded.get("url") or uploaded.get("thumbnail_url")


def creator_name_from_file(filename: str) -> str:
    return Path(filename).stem


def build_ops(entries: list[dict]) -> list[dict]:
    ops = []
    for entry in entries:
        if not entry.get("success"):
            continue
        thumbnail = thumbnail_url_from_entry(entry)
        if not thumbnail:
            continue
        ops.append({
            "creator_name": creator_name_from_file(entry["file"]),
            "thumbnail": thumbnail,
        })
    return ops


def write_bulk_script(ops: list[dict], output_path: Path) -> None:
    lines = [
        "// Avatar thumbnail updates — only updates the thumbnail field.",
        "// Run in mongosh: load('mongo_thumbnail_updates.js')",
        "",
        "db.creative_assets.bulkWrite([",
    ]
    for index, op in enumerate(ops):
        comma = "," if index < len(ops) - 1 else ""
        lines.append(
            "  { updateOne: {"
            f" filter: {{ creator_name: {json.dumps(op['creator_name'])}, type: 'avatar' }},"
            " update: { $set: {"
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
    parser = argparse.ArgumentParser(
        description="Generate MongoDB thumbnail update scripts from upload output."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="Upload files.txt output.")
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Output .js file for mongosh.",
    )
    args = parser.parse_args()

    entries = load_entries(args.input)
    ops = build_ops(entries)
    if not ops:
        raise SystemExit(f"No successful thumbnail uploads found in {args.input}")

    write_bulk_script(ops, args.output)
    print(f"Generated {len(ops)} thumbnail updates -> {args.output}")


if __name__ == "__main__":
    main()
