from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Flatten processed Pokémon JSON files into chunk-level records."
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path("data/processed/json"),
        help="Directory containing processed JSON files (default: data/processed/json).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/processed/chunks.jsonl"),
        help="Path to JSONL output file (default: data/processed/chunks.jsonl).",
    )
    parser.add_argument(
        "--use-merged",
        action="store_true",
        help="Export merged_chunks instead of raw chunks.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Optional limit on number of source JSON files to process.",
    )
    parser.add_argument(
        "--progress",
        action="store_true",
        help="Print simple progress updates while processing files.",
    )
    parser.add_argument(
        "--max-records",
        type=int,
        help="Optional limit on number of chunk records to emit (useful for spot checks).",
    )
    parser.add_argument(
        "--include-tags",
        action="store_true",
        help="Include document-level tags (types, categories) in each record.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def iter_chunk_records(
    data: Dict[str, Any],
    use_merged: bool,
    include_tags: bool,
) -> Iterable[Dict[str, Any]]:
    if not isinstance(data, dict):
        return
    document = data.get("document", {})
    chunks: Sequence[Dict[str, Any]] = data.get("merged_chunks" if use_merged else "chunks", [])

    doc_id = document.get("id")
    doc_title = document.get("title")
    names = document.get("names", {})
    types = document.get("types", [])
    categories = document.get("categories", [])

    for chunk in chunks:
        text = (chunk.get("text") or "").strip()
        if not text:
            continue
        section_path = chunk.get("section_path", [])
        context_parts: List[str] = []
        if doc_title:
            context_parts.append(doc_title)
        context_parts.extend(section_path)
        if context_parts:
            context_prefix = "｜".join(context_parts)
            embedding_text = f"{context_prefix}: {text}"
        else:
            embedding_text = text
        record: Dict[str, Any] = {
            "chunk_id": chunk.get("id"),
            "document_id": doc_id,
            "title": doc_title,
            "names": names,
            "section_path": section_path,
            "text": text,
            "embedding_text": embedding_text,
        }
        if include_tags:
            record["tags"] = {
                "types": types,
                "categories": categories,
            }
        yield record


def main() -> None:
    args = parse_args()
    output_path: Path = args.output
    output_path.parent.mkdir(parents=True, exist_ok=True)

    files = sorted(args.input_dir.glob("*.json"))
    if args.limit is not None:
        files = files[: args.limit]

    written = 0
    total_files = len(files)
    with output_path.open("w", encoding="utf-8") as fout:
        for index, path in enumerate(files, start=1):
            if args.progress:
                print(f"[{index}/{total_files}] Processing {path.name}")
            try:
                data = load_json(path)
            except json.JSONDecodeError as exc:
                print(f"Failed to load {path}: {exc}")
                continue

            for record in iter_chunk_records(data, args.use_merged, args.include_tags):
                fout.write(json.dumps(record, ensure_ascii=False) + "\n")
                written += 1
                if args.max_records is not None and written >= args.max_records:
                    print(f"Reached max_records={args.max_records}; stopping early.")
                    print(f"Wrote {written} records to {output_path}")
                    return

    print(f"Wrote {written} records to {output_path}")


if __name__ == "__main__":
    main()
