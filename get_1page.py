# pokemon_page_to_json.py
import re, time, json, unicodedata, sys
import requests, pandas as pd
from bs4 import BeautifulSoup

UA = {"User-Agent": "Mozilla/5.0 (compatible; PokemonRAG/0.1)"}

def fetch_html(url: str) -> str:
    r = requests.get(url, headers=UA, timeout=20)
    r.raise_for_status()
    return r.text

def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    s = re.sub(r"\[.*?\]", "", s)      # [1] [注1] 等の脚注を除去
    s = s.replace("\n", " ").strip()
    s = re.sub(r"\s+", " ", s)
    return s

def extract_dex_entries(soup: BeautifulSoup) -> dict:
    """ページ中の『図鑑説明』系テーブルから 作品名→説明文 を辞書で返す"""
    entries = {}
    for tbl in soup.find_all("table"):
        try:
            for df in pd.read_html(str(tbl)):
                df = df.copy()
                if isinstance(df.columns, pd.MultiIndex):
                    df.columns = ["_".join(map(str, c)) for c in df.columns]
                df.columns = [norm(str(c)) for c in df.columns]
                if df.shape[1] < 2:
                    continue
                title_col, text_col = df.columns[0], df.columns[1]
                for _, row in df.iterrows():
                    title = norm(str(row.get(title_col, "")))
                    text  = norm(str(row.get(text_col, "")))
                    if not title or len(text) < 4:
                        continue
                    # 作品名らしきキーワードが含まれる行だけ残す（ゆるめのフィルタ）
                    if any(k in title for k in ["ブラック", "ホワイト", "ダイヤ", "パール",
                                                "プラチナ", "ハートゴールド", "ソウルシルバー",
                                                "ソード", "シールド", "スカーレット", "バイオレット"]):
                        for t in re.split(r"[・/／,、\s]+", title):
                            t = t.strip()
                            if t:
                                entries[t] = text
        except ValueError:
            continue
    return entries

def extract_base_stats(soup: BeautifulSoup) -> dict:
    """HP/攻撃/防御/特攻/特防/素早/合計 を可能な範囲で抽出"""
    want = ["HP","攻撃","防御","特攻","とくこう","特防","とくぼう","素早","素早さ","すばやさ","合計","合"]
    def to_int(x):
        m = re.search(r"-?\d+", norm(str(x)))
        return int(m.group()) if m else None

    for tbl in soup.find_all("table"):
        try:
            for df in pd.read_html(str(tbl)):
                cols = [norm(str(c)) for c in df.columns]
                if sum(any(k in c for k in want) for c in cols) < 3:
                    continue
                row = df.iloc[0]
                def pick(keys):
                    for c in df.columns:
                        nc = norm(str(c))
                        if any(k in nc for k in keys):
                            return to_int(row.get(c, ""))
                    return None
                stats = {
                    "hp":   pick(["HP"]),
                    "atk":  pick(["攻撃"]),
                    "def":  pick(["防御"]),
                    "spa":  pick(["特攻","とくこう"]),
                    "spd":  pick(["特防","とくぼう"]),
                    "spe":  pick(["素早さ","素早","すばやさ"]),
                    "total":pick(["合計","合"]),
                }
                if stats.get("hp") is not None:
                    return stats
        except ValueError:
            continue
    return {}

def page_to_json(url: str) -> dict:
    html = fetch_html(url)
    soup = BeautifulSoup(html, "lxml")
    h1 = soup.find("h1")
    name = norm(h1.get_text()) if h1 else ""
    return {
        "name_ja": name,
        "url": url,
        "retrieved_at": int(time.time()),
        "dex_entries": extract_dex_entries(soup),
        "base_stats":  extract_base_stats(soup)
    }

def main():
    url = sys.argv[1] if len(sys.argv) > 1 else "https://wiki.xn--rckteqa2e.com/wiki/ガブリアス"
    data = page_to_json(url)
    print(json.dumps(data, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()

