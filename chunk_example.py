from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


DEFAULT_MAX_CHARS = 1200
DEFAULT_MIN_CHARS = 400


@dataclass
class ChunkAccumulator:
    doc_id: str
    section_path: List[str]
    anchors: List[str]
    level: int
    source_ids: List[str] = field(default_factory=list)
    texts: List[str] = field(default_factory=list)

    def can_accept(self, path: List[str], level: int, text: str, max_chars: int) -> bool:
        if not self.texts:
            return True
        if path != self.section_path or level != self.level:
            return False
        current_length = len(self.join_text())
        return current_length + len(text) + 2 <= max_chars

    def add(self, source_id: str, text: str) -> None:
        self.source_ids.append(source_id)
        self.texts.append(text.strip())

    def join_text(self) -> str:
        return "\n\n".join(t for t in self.texts if t)

    def to_dict(self, index: int) -> Dict[str, Any]:
        return {
            "id": f"{self.doc_id}#chunk-{index}",
            "section_path": self.section_path,
            "anchors": self.anchors,
            "level": self.level,
            "source_ids": self.source_ids,
            "text": self.join_text(),
        }


def iter_chunks(doc: Dict[str, Any], max_chars: int, min_chars: int) -> Iterable[Dict[str, Any]]:
    accum: Optional[ChunkAccumulator] = None
    output: List[Dict[str, Any]] = []
    doc_id = doc["document"]["id"]

    for unit in doc["chunks"]:
        text = unit.get("text", "").strip()
        if not text:
            continue

        section_path = unit.get("section_path") or []
        anchors = unit.get("anchors") or []
        level = unit.get("level", 0)
        source_id = unit.get("id")

        if accum is None:
            accum = ChunkAccumulator(
                doc_id=doc_id,
                section_path=section_path,
                anchors=anchors,
                level=level,
            )

        if not accum.can_accept(section_path, level, text, max_chars):
            output.append(accum.to_dict(len(output) + 1))
            accum = ChunkAccumulator(
                doc_id=doc_id,
                section_path=section_path,
                anchors=anchors,
                level=level,
            )

        accum.add(source_id, text)

    if accum and accum.texts:
        output.append(accum.to_dict(len(output) + 1))

    # Merge trailing chunk if it's below min_chars and we have at least two chunks from same section.
    if len(output) >= 2 and len(output[-1]["text"]) < min_chars:
        prev = output[-2]
        last = output[-1]
        if prev["section_path"] == last["section_path"]:
            prev["text"] = prev["text"] + "\n\n" + last["text"]
            prev["source_ids"].extend(last["source_ids"])
            output.pop()

    return output


def format_preview(chunk: Dict[str, Any], max_preview: int = 200) -> str:
    text = chunk["text"].strip().replace("\n", " ")
    if len(text) > max_preview:
        text = text[: max_preview - 3] + "..."
    path = " > ".join(chunk["section_path"]) or "イントロ"
    return f"- {chunk['id']} ({path}, {len(chunk['text'])}文字)\n  {text}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Show example chunking for a parsed Pokémon page.")
    parser.add_argument("json_path", type=Path, help="Path to gabrias.json (or similar parse output).")
    parser.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS, help="Maximum characters per chunk.")
    parser.add_argument("--min-chars", type=int, default=DEFAULT_MIN_CHARS, help="Minimum characters per chunk.")
    parser.add_argument("--limit", type=int, default=5, help="Number of chunk previews to display.")
    args = parser.parse_args()

    data = json.loads(args.json_path.read_text(encoding="utf-8"))
    chunked = list(iter_chunks(data, args.max_chars, args.min_chars))

    print(f"合計 {len(chunked)} チャンク (max={args.max_chars}文字, min={args.min_chars}文字)")
    for chunk in chunked[: args.limit]:
        print(format_preview(chunk))


if __name__ == "__main__":
    main()
