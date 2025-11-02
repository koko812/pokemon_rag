from __future__ import annotations

import argparse
import json
import re
import unicodedata
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Tuple

from bs4 import BeautifulSoup, NavigableString, Tag


HEADING_LEVELS = {"h2": 2, "h3": 3, "h4": 4}
FOOTNOTE_PATTERN = re.compile(r"\[[0-9０-９][^\]]*\]")


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", value)
    text = text.replace("\u00a0", " ")
    text = FOOTNOTE_PATTERN.sub("", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def slugify(value: str) -> str:
    text = normalize_text(value)
    # Replace separators with hyphen, drop characters that do not help identifying the anchor.
    text = re.sub(r"[\s／・/]+", "-", text)
    text = re.sub(r"[^\w\u3040-\u30ff\u4e00-\u9faf\u30a0-\u30ff-]", "", text)
    return text.lower() or "section"


def extract_heading(tag: Tag) -> Tuple[str, str | None]:
    headline = tag.find(class_="mw-headline")
    if headline:
        title = normalize_text(headline.get_text(" ", strip=True))
        anchor = headline.get("id")
        return title, anchor
    return normalize_text(tag.get_text(" ", strip=True)), None


def collect_list_lines(list_tag: Tag) -> List[str]:
    lines = []
    for li in list_tag.find_all("li", recursive=False):
        text = normalize_text(li.get_text(" ", strip=True))
        if not text:
            continue
        lines.append(f"- {text}")
    return lines


def collect_definition_lines(dl_tag: Tag) -> List[str]:
    lines: List[str] = []
    current_term = ""
    for child in dl_tag.children:
        if isinstance(child, NavigableString):
            continue
        if not isinstance(child, Tag):
            continue
        if child.name == "dt":
            current_term = normalize_text(child.get_text(" ", strip=True))
        elif child.name == "dd":
            definition = normalize_text(child.get_text(" ", strip=True))
            if not definition:
                continue
            if current_term:
                lines.append(f"{current_term}: {definition}")
            else:
                lines.append(definition)
    return lines


def text_blocks_from_tag(tag: Tag) -> List[str]:
    """Convert supported tags into clean text blocks suitable for RAG."""
    if tag.name == "p":
        text = normalize_text(tag.get_text(" ", strip=True))
        return [text] if text else []

    if tag.name in {"ul", "ol"}:
        lines = collect_list_lines(tag)
        return ["\n".join(lines)] if lines else []

    if tag.name == "dl":
        lines = collect_definition_lines(tag)
        return ["\n".join(lines)] if lines else []

    if tag.name == "blockquote":
        text = normalize_text(tag.get_text(" ", strip=True))
        return [text] if text else []

    if tag.name == "div":
        classes = set(tag.get("class", []))
        if classes & {"thumb", "hatnote", "toc", "toclimit-2", "navbox", "tleft", "tright"}:
            return []
        blocks: List[str] = []
        for child in tag.children:
            if isinstance(child, NavigableString):
                continue
            if isinstance(child, Tag):
                blocks.extend(text_blocks_from_tag(child))
        return blocks

    return []


def to_int(value: str | None) -> int | None:
    if not value:
        return None
    match = re.search(r"-?\d+", value)
    return int(match.group()) if match else None


def extract_infobox(soup: BeautifulSoup) -> Dict[str, Any]:
    table = soup.select_one("table.blueinfobox.infobox")
    if not table:
        return {}

    data: Dict[str, List[str]] = OrderedDict()
    for row in table.find_all("tr"):
        header = row.find("th")
        cells = row.find_all("td", recursive=False)
        if not header or not cells:
            continue
        key = normalize_text(header.get_text(" ", strip=True))
        if not key:
            continue

        value_parts: List[str] = []
        for cell in cells:
            # Replace <br> with explicit newlines before extracting text.
            for br in cell.find_all("br"):
                br.replace_with("\n")
            text = normalize_text(cell.get_text("\n", strip=True))
            lines = [line.strip() for line in text.split("\n") if line.strip()]
            value_parts.extend(lines)

        if not value_parts:
            continue

        if key in data:
            data[key].extend(value_parts)
        else:
            data[key] = value_parts

    return {key: values if len(values) > 1 else values[0] for key, values in data.items()}


def extract_categories(soup: BeautifulSoup) -> List[str]:
    categories: List[str] = []
    catlinks = soup.select_one("#catlinks ul")
    if not catlinks:
        return categories
    for li in catlinks.find_all("li", recursive=False):
        link = li.find("a")
        if not link:
            continue
        title = normalize_text(link.get_text(" ", strip=True))
        if title:
            categories.append(title)
    return categories


def iter_section_elements(heading_tag: Tag) -> Iterable[Tag | NavigableString]:
    """Yield siblings within a section until the next heading of the same or higher level."""
    if heading_tag.name is None or not heading_tag.name.startswith("h"):
        return
    level = int(heading_tag.name[1])
    for sibling in heading_tag.next_siblings:
        if isinstance(sibling, Tag) and sibling.name and sibling.name.startswith("h"):
            sibling_level = int(sibling.name[1])
            if sibling_level <= level:
                break
        yield sibling


STAT_LABEL_ALIASES = {
    "hp": {"HP"},
    "attack": {"こうげき", "攻撃"},
    "defense": {"ぼうぎょ", "防御"},
    "sp_attack": {"とくこう", "特攻"},
    "sp_defense": {"とくぼう", "特防"},
    "speed": {"すばやさ", "素早さ"},
    "total": {"合計", "合"},
}


def parse_stat_table(table: Tag) -> Dict[str, int]:
    stats: Dict[str, int] = {}
    for row in table.find_all("tr"):
        header_cell = row.find("th")
        value_cell = row.find("td")
        if not header_cell or not value_cell:
            continue
        label = normalize_text(header_cell.get_text(" ", strip=True))
        value = to_int(normalize_text(value_cell.get_text(" ", strip=True)))
        if value is None:
            continue
        for key, aliases in STAT_LABEL_ALIASES.items():
            if any(alias in label for alias in aliases):
                stats[key] = value
                break
    return stats


def parse_base_stats_section(soup: BeautifulSoup) -> List[Dict[str, Any]]:
    span = soup.select_one("span#種族値")
    if not span:
        return []
    heading = span.find_parent("h2")
    if not heading:
        return []

    forms: List[Dict[str, Any]] = []
    current_form: str | None = None

    for element in iter_section_elements(heading):
        if isinstance(element, NavigableString):
            continue
        if not isinstance(element, Tag):
            continue
        if element.name == "h3":
            current_form = normalize_text(element.get_text(" ", strip=True))
            continue
        if element.name != "table":
            continue
        stats = parse_stat_table(element)
        if not stats:
            continue
        forms.append(
            {
                "form": current_form or "標準",
                "stats": stats,
            }
        )
    return forms


def parse_wikitable(table: Tag) -> List[Dict[str, str]]:
    headers: List[str] = []
    rows: List[Dict[str, str]] = []

    for tr in table.find_all("tr"):
        cells = tr.find_all(["th", "td"])
        if not cells:
            continue

        if all(cell.name == "th" for cell in cells):
            headers = [normalize_text(cell.get_text(" ", strip=True)) for cell in cells]
            continue

        if not headers:
            continue

        row_data: Dict[str, str] = {}
        for idx, cell in enumerate(cells):
            if idx >= len(headers):
                break
            for br in cell.find_all("br"):
                br.replace_with("\n")
            value = normalize_text(cell.get_text("\n", strip=True))
            row_data[headers[idx]] = value

        if any(value for value in row_data.values()):
            rows.append(row_data)

    return rows


def parse_moves_section(soup: BeautifulSoup) -> Dict[str, List[Dict[str, str]]]:
    span = soup.select_one("span#おぼえるわざ")
    if not span:
        return {}
    heading = span.find_parent("h2")
    if not heading:
        return {}

    moves: Dict[str, List[Dict[str, str]]] = {}
    current_category: str | None = None

    for element in iter_section_elements(heading):
        if isinstance(element, NavigableString):
            continue
        if not isinstance(element, Tag):
            continue
        if element.name in {"h3", "h4"}:
            current_category = normalize_text(element.get_text(" ", strip=True))
            continue

        candidate_table: Tag | None = None
        if element.name == "table" and "wikitable" in element.get("class", []):
            candidate_table = element
        elif element.name == "div" and "noresize" in element.get("class", []):
            candidate_table = element.find("table", class_="wikitable")

        if candidate_table is None or not current_category:
            continue

        parsed_rows = parse_wikitable(candidate_table)
        if not parsed_rows:
            continue

        moves.setdefault(current_category, []).extend(parsed_rows)

    return moves


def extract_sections(content_root: Tag | None) -> Tuple[List[str], List[Dict[str, Any]]]:
    if content_root is None:
        return [], []

    intro_blocks: List[str] = []
    sections: List[Dict[str, Any]] = []
    current_section: Dict[str, Any] | None = None
    hierarchy: Dict[int, Dict[str, str]] = {}

    for element in content_root.children:
        if isinstance(element, NavigableString):
            text = normalize_text(str(element))
            if not text:
                continue
            if current_section:
                current_section["blocks"].append(text)
            else:
                intro_blocks.append(text)
            continue

        if not isinstance(element, Tag):
            continue

        if element.name in {"table", "style", "script"}:
            continue

        if element.name in HEADING_LEVELS:
            level = HEADING_LEVELS[element.name]
            title, anchor = extract_heading(element)
            if not title:
                continue

            for lvl in list(hierarchy.keys()):
                if lvl >= level:
                    hierarchy.pop(lvl)

            parent_titles = [info["title"] for lvl, info in sorted(hierarchy.items())]
            parent_anchors = [info["anchor"] for lvl, info in sorted(hierarchy.items())]

            section = {
                "level": level,
                "title": title,
                "anchor": anchor or slugify(title),
                "blocks": [],
                "parents": parent_titles,
                "parent_anchors": parent_anchors,
            }
            sections.append(section)
            hierarchy[level] = {"title": title, "anchor": section["anchor"]}
            current_section = section
            continue

        blocks = text_blocks_from_tag(element)
        if not blocks:
            continue

        if current_section:
            current_section["blocks"].extend(blocks)
        else:
            intro_blocks.extend(blocks)

    return intro_blocks, sections


def build_chunks(doc_id: str, title: str, intro_blocks: Sequence[str], sections: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    chunks: List[Dict[str, Any]] = []

    for idx, text in enumerate(intro_blocks, start=1):
        chunk = {
            "id": f"{doc_id}#intro-{idx}",
            "title": title,
            "section_path": [],
            "anchors": [],
            "level": 0,
            "text": text,
        }
        chunks.append(chunk)

    for section in sections:
        section_anchor = section["anchor"]
        section_slug = section_anchor or slugify(section["title"])
        section_path = section["parents"] + [section["title"]]
        anchors = section["parent_anchors"] + [section_anchor]

        for idx, text in enumerate(section["blocks"], start=1):
            chunk = {
                "id": f"{doc_id}#{section_slug}-{idx}",
                "title": section["title"],
                "section_path": section_path,
                "anchors": anchors,
                "level": section["level"],
                "text": text,
            }
            chunks.append(chunk)

    return chunks


def load_html(path: Path) -> BeautifulSoup:
    html = path.read_text(encoding="utf-8")
    return BeautifulSoup(html, "lxml")


def parse_document(path: Path) -> Dict[str, Any]:
    soup = load_html(path)

    doc_id = path.stem
    html_tag = soup.find("html")
    lang = html_tag.get("lang") if html_tag and html_tag.has_attr("lang") else None

    title_tag = soup.select_one("h1 .mw-page-title-main")
    title = normalize_text(title_tag.get_text(" ", strip=True)) if title_tag else doc_id

    content_root = soup.select_one("#mw-content-text .mw-parser-output")
    intro_blocks, sections = extract_sections(content_root)
    summary = intro_blocks[0] if intro_blocks else ""

    infobox = extract_infobox(soup)
    categories = extract_categories(soup)

    names: Dict[str, str] = {"ja": title}
    english_name = infobox.get("英語名")
    if isinstance(english_name, list):
        if english_name:
            names["en"] = english_name[0]
    elif isinstance(english_name, str) and english_name:
        names["en"] = english_name

    romaji_name = infobox.get("公式ローマ字表記")
    if isinstance(romaji_name, list):
        if romaji_name:
            names["romaji"] = romaji_name[0]
    elif isinstance(romaji_name, str) and romaji_name:
        names["romaji"] = romaji_name

    document: Dict[str, Any] = {
        "id": doc_id,
        "title": title,
        "lang": lang or "ja",
        "source_path": str(path),
        "summary": summary,
        "introduction": list(intro_blocks),
        "categories": categories,
        "infobox": infobox,
        "names": names,
    }

    types_value = infobox.get("タイプ")
    if types_value:
        if isinstance(types_value, list):
            joined = " ".join(types_value)
        else:
            joined = str(types_value)
        type_tokens = [
            normalize_text(token)
            for token in re.split(r"[・/／,\s]+", joined)
            if normalize_text(token)
        ]
        if type_tokens:
            document["types"] = type_tokens

    document["categories"] = categories

    base_stats = parse_base_stats_section(soup)
    if base_stats:
        document["base_stats"] = base_stats

    moves = parse_moves_section(soup)
    if moves:
        document["moves"] = moves

    chunks = build_chunks(doc_id, title, intro_blocks, sections)

    return {"document": document, "chunks": chunks}


def main() -> None:
    parser = argparse.ArgumentParser(description="Parse gabrias.html into structured JSON suitable for RAG.")
    parser.add_argument("path", nargs="?", default="gabrias.html", help="Path to the saved HTML page.")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Optional path to write the resulting JSON. If omitted, prints to stdout.",
    )
    args = parser.parse_args()

    input_path = Path(args.path)
    if not input_path.exists():
        raise SystemExit(f"Input file not found: {input_path}")

    data = parse_document(input_path)
    payload = json.dumps(data, ensure_ascii=False, indent=2)

    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload)


if __name__ == "__main__":
    main()
