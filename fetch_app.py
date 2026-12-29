import datetime
import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

RSS_URL = "https://www.app.com.pk/business/feed/?paged={}"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/rss+xml, application/xml, text/html;q=0.9, */*;q=0.8",
}
TOLA_GRAMS = 11.664
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}


class Article(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.widget_depth = None
        self.content_depth = None
        self.content_count = 0
        self.published = None
        self.text = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and attrs.get("property") == "article:published_time":
            self.published = attrs.get("content")
        classes = (attrs.get("class") or "").split()
        if "elementor-widget-cmsmasters-post-content" in classes:
            self.widget_depth = self.depth
        if self.widget_depth is not None and "entry-content" in classes:
            self.content_depth = self.depth
            self.content_count += 1
        if tag not in VOID:
            self.depth += 1

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        self.depth = max(0, self.depth - 1)
        if self.content_depth is not None and self.depth <= self.content_depth:
            self.content_depth = None
        if self.widget_depth is not None and self.depth <= self.widget_depth:
            self.widget_depth = None

    def handle_data(self, data):
        if self.content_depth is not None:
            self.text.append(data)


def fetch_text(url: str) -> str:
    if not url.startswith("https://www.app.com.pk/business/"):
        raise RuntimeError("APP URL is not allowlisted")
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=10) as resp:
        final = urllib.parse.urlsplit(resp.url)
        if resp.status != 200 or final.scheme != "https" or final.hostname != "www.app.com.pk" or not final.path.startswith("/business/"):
            raise RuntimeError("APP returned an unexpected status or redirect")
        body = resp.read(300001)
        if len(body) > 300000:
            raise RuntimeError("APP response too large")
        return body.decode("utf-8", errors="strict")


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
    if expected <= 0 or abs(quote - expected) / expected > 0.001:
        raise RuntimeError("APP 10-gram quote does not match per-tola rate")
    return quote


def main() -> None:
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5)))
    target_url = ""
    target_title = ""
    for page_num in range(1, 4):
        root = ET.fromstring(fetch_text(RSS_URL.format(page_num)))
        for item in root.findall("./channel/item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            published = (item.findtext("pubDate") or "").strip()
            if not re.search(r"\bgold\b.*\bprices?\b|\bprices?\b.*\bgold\b", title, re.I):
                continue
            try:
                age = now - datetime.datetime.strptime(published, "%a, %d %b %Y %H:%M:%S %z").astimezone(now.tzinfo)
            except ValueError:
                continue
            if (datetime.timedelta(hours=-1) <= age <= datetime.timedelta(days=7)
                    and link.startswith("https://www.app.com.pk/business/")):
                target_url, target_title = link, title
                break
        if target_url:
            break

    if not target_url:
        raise RuntimeError("No matching APGJSA gold report in APP RSS")

    article = Article()
    article.feed(fetch_text(target_url))
    if article.content_count != 1 or not article.published:
        raise RuntimeError("APP article layout or publication date changed")
    dt = datetime.datetime.fromisoformat(article.published)
    if dt.tzinfo is None:
        raise RuntimeError("APP publication time lacks timezone")
    pkt = dt.astimezone(now.tzinfo)
    announced_date = pkt.strftime("%Y-%m-%d")
    if pkt.date() > now.date() or pkt.date() < (now - datetime.timedelta(days=7)).date():
        raise RuntimeError("APP report date is stale or in the future")
    plain = re.sub(r"\s+", " ", " ".join(article.text)).strip()
    dateline = re.search(r"\b(?:ISLAMABAD|KARACHI),\s*([A-Za-z]+)\s+(\d{1,2})\s*\(APP\)", plain, re.I)
    if not dateline or "All Pakistan Sarafa Gems and Jewellers Association" not in plain or "local market" not in plain:
        raise RuntimeError("APP dateline or APGJSA attribution missing")
    fmt = "%B %d %Y" if len(dateline.group(1)) > 3 else "%b %d %Y"
    line_date = datetime.datetime.strptime(f"{dateline.group(1)} {dateline.group(2)} {pkt.year}", fmt).date()
    if line_date != pkt.date():
        raise RuntimeError("APP dateline and publication date disagree")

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
    if silver_tola is None or not (500 <= silver_tola <= 100000):
        raise RuntimeError("Failed to verify silver per-tola rate")

    m_s10 = re.search(r"10\s*grams?\s+of\s+silver\b.{0,100}?\b(?:settle\s+at|stood\s+at|at|to)\s+Rs\.?\s*([0-9,]+(?:\.\d{1,2})?)", plain, re.I)
    silver_10g = valid_10g(parse_num(m_s10.group(1)) if m_s10 else None, silver_tola, 1.0)
    if gold_10g is None or gold_22k_10g is None or silver_10g is None:
        raise RuntimeError("APP report is missing a required 10-gram quote")

    payload = {
        "source": "APP (APGJSA rates)",
        "source_url": target_url,
        "headline": target_title,
        "announced_date": announced_date,
        "fetched_at_utc": now.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "gold_24k_tola": gold_24k,
        "gold_24k_10g": gold_10g,
        "gold_22k_10g": gold_22k_10g,
        "silver_tola": silver_tola,
        "silver_10g": silver_10g,
    }
    output = Path("latest.json")
    previous = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {}
    comparable = lambda value: {key: val for key, val in value.items() if key != "fetched_at_utc"}
    if comparable(previous) == comparable(payload):
        print("No new APP report; latest.json unchanged")
        return
    output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print("Staged APP report:", payload["announced_date"], payload["gold_24k_tola"], payload["silver_tola"])


if __name__ == "__main__":
    main()
