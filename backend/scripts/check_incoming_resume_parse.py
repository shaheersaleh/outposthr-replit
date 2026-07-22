from __future__ import annotations

import argparse
import json
import mimetypes
from pathlib import Path

from app.outposthr.service import _resume_text_from_bytes


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Check how an incoming BambooHR resume attachment is parsed."
    )
    parser.add_argument("resume", type=Path, help="Path to a PDF, DOCX, or text resume.")
    parser.add_argument(
        "--content-type",
        default="",
        help="Optional content type from BambooHR, for example application/pdf.",
    )
    parser.add_argument("--preview-chars", type=int, default=900)
    args = parser.parse_args()

    if not args.resume.is_file():
        raise SystemExit(f"Missing resume file: {args.resume}")

    content_type = args.content_type or mimetypes.guess_type(args.resume.name)[0] or ""
    content = args.resume.read_bytes()
    text = _resume_text_from_bytes(content, content_type)

    result = {
        "file": str(args.resume),
        "contentType": content_type or "unknown",
        "bytes": len(content),
        "parsed": bool(text.strip()),
        "characters": len(text),
        "preview": text[: max(args.preview_chars, 0)],
    }
    print(json.dumps(result, indent=2))

    if not text.strip():
        raise SystemExit(1)


if __name__ == "__main__":
    main()
