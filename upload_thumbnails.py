#!/usr/bin/env python3
"""
Batch-upload avatar thumbnail images to the Vibelets onboard agent API.

Reads every image in an input folder (e.g. input1/), sends multipart POST
requests with files=<image> (same as manual Postman/curl), saves all responses
to a matching output folder (e.g. output1/), and writes each response's files
field to outputN/file.txt.

Usage:
    python upload_thumbnails.py --input input1
    python upload_thumbnails.py --input input1 --resume
    python upload_thumbnails.py --all
"""

import argparse
import json
import mimetypes
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
UPLOAD_URL = "https://dev-api.vibelets.ai/au-user-onboard-agent/v1/upload"

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".tif"}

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


def output_dir_for_input(input_dir: Path) -> Path:
    name = input_dir.name
    if re.fullmatch(r"input\d+", name):
        return ROOT / name.replace("input", "output", 1)
    return ROOT / f"output_{name}"


def list_images(input_dir: Path) -> list[Path]:
    if not input_dir.is_dir():
        print(f"Error: input folder not found: {input_dir}", file=sys.stderr)
        sys.exit(1)

    return sorted(
        p for p in input_dir.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    )


def parse_response_body(response: requests.Response):
    try:
        return response.json()
    except ValueError:
        return {"raw_text": response.text}


def upload_file(path: Path, token: str, *, creative: bool = False) -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"

    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            with path.open("rb") as handle:
                multipart = [("files", (path.name, handle, mime_type))]
                if creative:
                    multipart.insert(0, ("creative", (None, "true")))
                response = requests.post(
                    UPLOAD_URL,
                    headers=headers,
                    files=multipart,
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


def load_completed(files_path: Path) -> set[str]:
    if not files_path.is_file():
        return set()
    try:
        entries = json.loads(files_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return set()
    return {e["file"] for e in entries if e.get("success")}


def process_folder(input_dir: Path, token: str, *, creative: bool, resume: bool) -> None:
    output_dir = output_dir_for_input(input_dir)
    responses_path = output_dir / "responses.json"
    files_path = output_dir / "file.txt"

    images = list_images(input_dir)
    if not images:
        print(f"No image files found in {input_dir}")
        return

    completed = load_completed(files_path) if resume else set()
    pending = [img for img in images if img.name not in completed]
    if resume and completed:
        print(f"Skipping {len(completed)} already uploaded file(s)")

    if not pending:
        print(f"All {len(images)} file(s) in {input_dir.name} already uploaded.")
        return

    mode = "creative" if creative else "default (manual)"
    print(f"\nUploading {len(pending)} thumbnail(s) from {input_dir.name} -> {output_dir.name} [{mode}]\n")

    results: list[dict] = []
    if resume and responses_path.is_file():
        try:
            results = json.loads(responses_path.read_text(encoding="utf-8")).get("results", [])
        except (json.JSONDecodeError, OSError):
            results = []

    for index, image in enumerate(pending, start=1):
        print(f"[{index}/{len(pending)}] {image.name} ... ", end="", flush=True)
        result = upload_file(image, token, creative=creative)
        results.append(result)
        save_results(results, responses_path)
        save_files_fields(results, files_path)
        status = "OK" if result["success"] else "FAILED"
        code = result["status_code"] if result["status_code"] is not None else "error"
        print(f"{status} ({code})")

    succeeded = sum(1 for r in results if r["success"])
    print(f"\nDone: {succeeded}/{len(results)} succeeded")
    print(f"Responses saved to {responses_path}")
    print(f"Files fields saved to {files_path}")


def discover_input_folders() -> list[Path]:
    folders = sorted(
        p for p in ROOT.iterdir()
        if p.is_dir() and re.fullmatch(r"input\d+", p.name)
    )
    return folders


def main() -> None:
    parser = argparse.ArgumentParser(description="Batch upload avatar thumbnails to Vibelets API.")
    parser.add_argument("--input", type=Path, help="Input folder with image files (e.g. input1).")
    parser.add_argument(
        "--all",
        action="store_true",
        help="Process every inputN folder in the project root.",
    )
    parser.add_argument(
        "--creative",
        action="store_true",
        help="Send creative=true (uploads to /uploads/creative/). Default matches manual upload.",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Skip files already marked successful in output file.txt.",
    )
    args = parser.parse_args()

    if args.all:
        folders = discover_input_folders()
        if not folders:
            print("No inputN folders found.")
            sys.exit(0)
    elif args.input:
        folders = [args.input if args.input.is_absolute() else ROOT / args.input]
    else:
        parser.error("Provide --input input1 or --all")

    token = load_token()
    for folder in folders:
        process_folder(folder, token, creative=args.creative, resume=args.resume)


if __name__ == "__main__":
    main()
