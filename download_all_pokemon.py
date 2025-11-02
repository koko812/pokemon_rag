from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup


BASE_URL = "https://wiki.xn--rckteqa2e.com"
LIST_PATH = "/wiki/%E3%83%9D%E3%82%B1%E3%83%A2%E3%83%B3%E4%B8%80%E8%A6%A7"
UA = {"User-Agent": "Mozilla/5.0 (compatible; PokemonRAG/0.1)"}


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    text = value.replace("\u00a0", " ").strip()
    text = re.sub(r"\s+", " ", text)
    return text


def fetch_html(session: requests.Session, url: str) -> str:
    response = session.get(url, headers=UA, timeout=30)
    response.raise_for_status()
    return response.text


def extract_pokemon_links(list_html: str) -> List[Tuple[str, str]]:
    soup = BeautifulSoup(list_html, "lxml")
    content = soup.select_one("#mw-content-text .mw-parser-output")
    if not content:
        return []

    links: Dict[str, str] = {}
    for table in content.select("table.bluetable"):
        for row in table.find_all("tr"):
            cells = row.find_all("td")
            if len(cells) < 2:
                continue
            anchor = cells[1].find("a")
            if not anchor:
                continue
            href = anchor.get("href")
            if not href or not href.startswith("/wiki/"):
                continue
            url = urljoin(BASE_URL, href)
            title = normalize_text(anchor.get_text(" ", strip=True))
            links.setdefault(url, title)
    return [(name, url) for url, name in links.items()]


def extract_infobox_field(soup: BeautifulSoup, label_keywords: Iterable[str]) -> Optional[str]:
    table = soup.select_one("table.blueinfobox")
    if not table:
        return None
    for row in table.find_all("tr"):
        header = row.find("th")
        cell = row.find("td")
        if not header or not cell:
            continue
        header_text = normalize_text(header.get_text(" ", strip=True))
        if any(keyword in header_text for keyword in label_keywords):
            for br in cell.find_all("br"):
                br.replace_with("\n")
            raw = normalize_text(cell.get_text("\n", strip=True))
            if raw:
                return raw.split("\n")[0]
    return None


def slugify_ascii(value: str | None) -> str:
    if not value:
        return ""
    text = normalize_text(value)
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    text = text.strip("-")
    return text


def choose_filename(
    romaji: Optional[str],
    english: Optional[str],
    fallback: str,
    used: set[str],
) -> str:
    for candidate in (romaji, english):
        slug = slugify_ascii(candidate)
        if slug:
            base = slug
            break
    else:
        base = slugify_ascii(fallback) or "pokemon"

    name = base
    counter = 2
    while name in used:
        name = f"{base}-{counter}"
        counter += 1
    used.add(name)
    return name


def extract_fallback_slug(url: str, soup: BeautifulSoup) -> str:
    heading = soup.select_one("h1 .mw-page-title-main")
    if heading:
        return normalize_text(heading.get_text(" ", strip=True))
    return url.rsplit("/", 1)[-1]


def download_all(
    output_dir: Path,
    delay: float,
    limit: Optional[int],
    manifest_path: Path,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    list_url = urljoin(BASE_URL, LIST_PATH)
    list_html = fetch_html(session, list_url)
    entries = extract_pokemon_links(list_html)
    if limit is not None:
        entries = entries[:limit]

    manifest: List[Dict[str, str]] = []
    used_filenames: set[str] = set()

    for idx, (name_ja, url) in enumerate(entries, start=1):
        try:
            html = fetch_html(session, url)
        except requests.RequestException as exc:
            print(f"[{idx}/{len(entries)}] Failed to fetch {url}: {exc}")
            continue

        soup = BeautifulSoup(html, "lxml")
        romaji = extract_infobox_field(soup, ["公式ローマ字表記"])
        english = extract_infobox_field(soup, ["英語名"])
        fallback = extract_fallback_slug(url, soup)
        filename = choose_filename(romaji, english, fallback, used_filenames)

        filepath = output_dir / f"{filename}.html"
        filepath.write_text(html, encoding="utf-8")

        manifest.append(
            {
                "name_ja": name_ja,
                "url": url,
                "filename": filepath.name,
                "romaji": romaji or "",
                "english": english or "",
            }
        )

        print(f"[{idx}/{len(entries)}] Saved {name_ja} -> {filepath.name}")
        if delay:
            time.sleep(delay)

    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote manifest with {len(manifest)} entries to {manifest_path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Download all Pokémon HTML pages and save using romaji filenames.")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("data/raw/html"),
        help="Directory to save downloaded HTML files.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.25,
        help="Seconds to sleep between requests (default: 0.25).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Optional limit on the number of Pokémon to download (for testing).",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        help="Optional path for the download manifest (defaults to <out-dir>/manifest.json).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    out_dir: Path = args.out_dir
    manifest_path = args.manifest or (out_dir / "manifest.json")
    download_all(out_dir, args.delay, args.limit, manifest_path)


if __name__ == "__main__":
    main()
