from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

from chunk_example import iter_chunks
from parse_gabrias import parse_document


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Parse downloaded Pokémon HTML files into structured JSON (document + chunks)."
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path("data/raw/html"),
        help="Directory containing HTML files (default: data/raw/html).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/processed/json"),
        help="Directory to write JSON files (default: data/processed/json).",
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=1200,
        help="Maximum characters per merged chunk (default: 1200).",
    )
    parser.add_argument(
        "--min-chars",
        type=int,
        default=400,
        help="Minimum characters per merged chunk (default: 400).",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        help="Optional path to save manifest JSON (defaults to <output-dir>/manifest.json).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Optional limit for number of HTML files to process (useful for testing).",
    )
    return parser.parse_args()


def load_and_parse(path: Path) -> Dict[str, Any]:
    return parse_document(path)


def main() -> None:
    args = parse_args()
    input_dir: Path = args.input_dir
    output_dir: Path = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = args.manifest or (output_dir / "manifest.json")
    manifest: List[Dict[str, Any]] = []

    html_files = sorted(input_dir.glob("*.html"))
    if args.limit is not None:
        html_files = html_files[: args.limit]
    total = len(html_files)
    if not total:
        raise SystemExit(f"No HTML files found in {input_dir}")

    for idx, html_path in enumerate(html_files, start=1):
        try:
            parsed = load_and_parse(html_path)
        except Exception as exc:  # noqa: BLE001
            print(f"[{idx}/{total}] Failed to parse {html_path.name}: {exc}")
            continue

        merged_chunks = list(iter_chunks(parsed, args.max_chars, args.min_chars))
        parsed["merged_chunks"] = merged_chunks

        output_path = output_dir / f"{html_path.stem}.json"
        output_path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")

        document = parsed["document"]
        manifest.append(
            {
                "id": document.get("id"),
                "title": document.get("title"),
                "source_html": str(html_path),
                "output_json": str(output_path),
                "chunk_count": len(parsed.get("chunks", [])),
                "merged_chunk_count": len(merged_chunks),
            }
        )
        print(f"[{idx}/{total}] Parsed {html_path.name} -> {output_path.name} ({len(merged_chunks)} chunks)")

    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote manifest with {len(manifest)} entries to {manifest_path}")


if __name__ == "__main__":
    main()
