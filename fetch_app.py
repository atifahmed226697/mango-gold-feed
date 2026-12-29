import datetime
import html
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

RSS_URL = "https://www.app.com.pk/?s=per+tola+gold&feed=rss2"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/rss+xml, application/xml, text/html;q=0.9, */*;q=0.8",
}
TOLA_GRAMS = 11.664


def fetch_text(url: str) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=20) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} for {url}")
        return resp.read().decode("utf-8", errors="replace")


def parse_num(raw: str):
    clean = raw.replace(",", "").strip()
    if not re.fullmatch(r"\d+(?:\.\d{1,2})?", clean):
        return None
    val = float(clean)
    return val if val > 0 else None


def valid_10g(quote, per_tola: float, ratio: float):
    if quote is None:
        return None
    expected = per_tola * 10 / TOLA_GRAMS * ratio
    if expected <= 0 or abs(quote - expected) / expected > 0.002:
        return None
    return quote


def main() -> None:
    rss_xml = fetch_text(RSS_URL)
    root = ET.fromstring(rss_xml)
    target_url = ""
    target_title = ""
    for item in root.findall("./channel/item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if link.startswith("https://www.app.com.pk/") and "gold" in title.lower() and "tola" in title.lower():
            target_url = link
            target_title = title
            break

    if not target_url:
        raise RuntimeError("No matching APGJSA gold report in APP RSS")

    page_html = fetch_text(target_url)
    m_pub = re.search(r'article:published_time["\']\s+content=["\']([^"\']+)["\']', page_html, re.I)
    if not m_pub:
        raise RuntimeError("Missing article:published_time")

    dt = datetime.datetime.fromisoformat(m_pub.group(1))
    pkt = dt.astimezone(datetime.timezone(datetime.timedelta(hours=5)))
    announced_date = pkt.strftime("%Y-%m-%d")

    plain = re.sub(r"<script\b[^>]*>.*?</script>", " ", page_html, flags=re.I | re.S)
    plain = re.sub(r"<style\b[^>]*>.*?</style>", " ", plain, flags=re.I | re.S)
    plain = html.unescape(re.sub(r"<[^>]+>", " ", plain))
    plain = re.sub(r"\s+", " ", plain).strip()

    gold_24k = None
    m = re.search(r"24-karat\s+gold\s+per\s+tola\b.{0,100}?\b(?:settle\s+at|at|to)\s+Rs\.?\s*([0-9,]+(?:\.\d{1,2})?)", plain, re.I)
    if not m:
        m = re.search(r"24-karat\s+gold\s+remained\s+unchanged\s+at\s+Rs\.?\s*([0-9,]+(?:\.\d{1,2})?)\s+per\s+tola", plain, re.I)
    if m:
        gold_24k = parse_num(m.group(1))

    if gold_24k is None or not (50000 <= gold_24k <= 2000000):
        raise RuntimeError("Failed to verify 24K gold per-tola rate")

    m_g10 = re.search(r"10\s*grams?\s+of\s+24-karat\s+gold\b.{0,100}?\b(?:settle\s+at|at|to)\s+Rs\.?\s*([0-9,]+(?:\.\d{1,2})?)", plain, re.I)
    gold_10g = valid_10g(parse_num(m_g10.group(1)) if m_g10 else None, gold_24k, 1.0)

    m_g22 = re.search(r"10\s*grams?\s+of\s+22-karat\s+gold\b.{0,100}?\b(?:settle\s+at|at|to)\s+Rs\.?\s*([0-9,]+(?:\.\d{1,2})?)", plain, re.I)
    gold_22k_10g = valid_10g(parse_num(m_g22.group(1)) if m_g22 else None, gold_24k, 22 / 24)

    silver_tola = None
    m_s = re.search(r"silver\s+per\s+tola\b.{0,100}?\b(?:settle\s+at|at|to)\s+Rs\.?\s*([0-9,]+(?:\.\d{1,2})?)", plain, re.I)
    if not m_s:
        m_s = re.search(r"silver\s+remained\s+unchanged\s+at\s+Rs\.?\s*([0-9,]+(?:\.\d{1,2})?)\s+per\s+tola", plain, re.I)
    if m_s:
        silver_tola = parse_num(m_s.group(1))
    if silver_tola is not None and not (500 <= silver_tola <= 100000):
        silver_tola = None

    m_s10 = re.search(r"10\s*grams?\s+of\s+silver\b.{0,100}?\b(?:settle\s+at|stood\s+at|at|to)\s+Rs\.?\s*([0-9,]+(?:\.\d{1,2})?)", plain, re.I)
    silver_10g = valid_10g(parse_num(m_s10.group(1)) if m_s10 else None, silver_tola, 1.0) if silver_tola else None

    payload = {
        "source": "APP (APGJSA rates)",
        "source_url": target_url,
        "headline": target_title,
        "announced_date": announced_date,
        "fetched_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "gold_24k_tola": gold_24k,
        "gold_24k_10g": gold_10g,
        "gold_22k_10g": gold_22k_10g,
        "silver_tola": silver_tola,
        "silver_10g": silver_10g,
    }
    Path("latest.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print("Updated latest.json:", payload["announced_date"], payload["gold_24k_tola"], payload["silver_tola"])


if __name__ == "__main__":
    main()
