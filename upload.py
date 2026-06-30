#!/usr/bin/env python3
"""
Batch-upload videos to the Vibelets onboard agent API.

Reads every video in input/, sends multipart POST requests with creative=true
and files=<video>, saves all responses to output/responses.json, and writes
each response's files field to output/files.txt.

Usage:
    python upload.py
    python upload.py --input input --output output/responses.json --files-output output/files.txt
"""

import argparse
import json
import mimetypes
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
INPUT_DIR = ROOT / "input"
OUTPUT_DIR = ROOT / "output"
DEFAULT_RESPONSES_FILE = OUTPUT_DIR / "responses.json"
DEFAULT_FILES_FILE = OUTPUT_DIR / "files.txt"

UPLOAD_URL = "https://dev-api.vibelets.ai/au-user-onboard-agent/v1/upload"

VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".webm", ".mkv", ".m4v", ".wmv", ".flv"}

MAX_RETRIES = 3
RETRY_BACKOFF = 4


def load_token() -> str:
    load_dotenv(ROOT / ".env")
    load_dotenv(ROOT.parent / ".env")
    token = os.getenv("token", "").strip()
    if not token:
        print("Error: set token in video-upload/.env or the parent .env file.", file=sys.stderr)
        sys.exit(1)
    return token


def list_videos(input_dir: Path) -> list[Path]:
    if not input_dir.is_dir():
        print(f"Error: input folder not found: {input_dir}", file=sys.stderr)
        sys.exit(1)

    files = sorted(
        p for p in input_dir.iterdir()
        if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
    )
    return files


def parse_response_body(response: requests.Response):
    try:
        return response.json()
    except ValueError:
        return {"raw_text": response.text}


def upload_file(path: Path, token: str) -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"

    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            with path.open("rb") as handle:
                response = requests.post(
                    UPLOAD_URL,
                    headers=headers,
                    files=[
                        ("creative", (None, "true")),
                        ("files", (path.name, handle, mime_type)),
                    ],
                    timeout=600,
                )

            body = parse_response_body(response)
            return {
                "file": path.name,
                "path": str(path),
                "status_code": response.status_code,
                "success": response.ok,
                "response": body,
                "uploaded_at": datetime.now(timezone.utc).isoformat(),
            }
        except requests.RequestException as exc:
            last_error = str(exc)
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_BACKOFF * (2 ** (attempt - 1)))

    return {
        "file": path.name,
        "path": str(path),
        "status_code": None,
        "success": False,
        "response": {"error": last_error},
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
    }


def save_results(results: list[dict], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "url": UPLOAD_URL,
        "total": len(results),
        "succeeded": sum(1 for r in results if r["success"]),
        "failed": sum(1 for r in results if not r["success"]),
        "results": results,
    }
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def save_files_fields(results: list[dict], files_path: Path) -> None:
    """Write the files field from every API response to a txt file."""
    files_path.parent.mkdir(parents=True, exist_ok=True)
    entries = []
    for result in results:
        response = result.get("response")
        files = response.get("files") if isinstance(response, dict) else None
        entries.append({
            "file": result["file"],
            "success": result["success"],
            "files": files,
        })
    files_path.write_text(json.dumps(entries, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Batch upload videos to Vibelets API.")
    parser.add_argument("--input", type=Path, default=INPUT_DIR, help="Folder with video files.")
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_RESPONSES_FILE,
        help="JSON file to write responses into.",
    )
    parser.add_argument(
        "--files-output",
        type=Path,
        default=DEFAULT_FILES_FILE,
        help="Txt file to write each response's files field into.",
    )
    args = parser.parse_args()

    token = load_token()
    videos = list_videos(args.input)
    if not videos:
        print(f"No video files found in {args.input}")
        print(f"Supported extensions: {', '.join(sorted(VIDEO_EXTENSIONS))}")
        sys.exit(0)

    print(f"Uploading {len(videos)} file(s) to {UPLOAD_URL}\n")
    results: list[dict] = []

    for index, video in enumerate(videos, start=1):
        print(f"[{index}/{len(videos)}] {video.name} ... ", end="", flush=True)
        result = upload_file(video, token)
        results.append(result)
        status = "OK" if result["success"] else "FAILED"
        code = result["status_code"] if result["status_code"] is not None else "error"
        print(f"{status} ({code})")

    save_results(results, args.output)
    save_files_fields(results, args.files_output)
    succeeded = sum(1 for r in results if r["success"])
    print(f"\nDone: {succeeded}/{len(results)} succeeded")
    print(f"Responses saved to {args.output}")
    print(f"Files fields saved to {args.files_output}")


if __name__ == "__main__":
    main()
