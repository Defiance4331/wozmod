"""Batch CLI for FontForge-authored UI/HUD/menu/banner faces (`wozmod.fonts.ff_render`)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .ff_render import render_request


def render_requests(requests: list[dict], output_dir: Path) -> list[dict]:
    if not isinstance(requests, list):
        raise ValueError("ff batch requests must be a JSON list")
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = []
    for index, request in enumerate(requests):
        if not isinstance(request, dict) or not isinstance(request.get("family"), str):
            raise ValueError(f"ff batch request {index} must name a family")
        image, metrics = render_request(request)
        filename = f"{index:06d}.png"
        image.save(output_dir / filename, compress_level=1)
        manifest.append({
            "index": index,
            "request": request,
            "file": filename,
            "metrics": metrics,
        })
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("requests", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    try:
        requests = json.loads(args.requests.read_text(encoding="utf-8"))
        manifest = render_requests(requests, args.output_dir)
    except (OSError, TypeError, ValueError, KeyError) as error:
        print(f"ff batch: {error}", file=sys.stderr)
        return 2
    print(json.dumps({"count": len(manifest), "manifest": str(args.output_dir / "manifest.json")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
