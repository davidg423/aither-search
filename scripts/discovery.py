"""Check public discovery endpoints and optionally notify IndexNow."""
import argparse
import json
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

BASE = "https://aither-search.vercel.app"
PAGES = ["/", "/website-improvements.html", "/local-business-ai-search-guide.html", "/example-website-review.html"]


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.canonical = ""
        self.schema = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "link" and a.get("rel") == "canonical":
            self.canonical = a.get("href", "")
        if tag == "script" and a.get("type") == "application/ld+json":
            self.schema = True


def fetch(path):
    req = urllib.request.Request(BASE + path, headers={"User-Agent": "AitherDiscoveryMonitor/1.0"})
    with urllib.request.urlopen(req, timeout=20) as response:
        return response.status, response.read(4_000_000).decode("utf-8", errors="replace")


def collect():
    results = []
    for path in PAGES:
        try:
            status, body = fetch(path)
            page = Page()
            page.feed(body)
            results.append(dict(check=path, status="ok" if status == 200 else "issue",
                                detail=f"HTTP {status}; canonical {'matches' if page.canonical == BASE + path else 'needs review'}; "
                                       f"structured data {'present' if page.schema else 'not present'}"))
        except (OSError, ValueError) as err:
            results.append(dict(check=path, status="error", detail=str(err)))
    for path in ("/robots.txt", "/sitemap.xml"):
        try:
            status, body = fetch(path)
            if path.endswith(".xml"):
                root = ET.fromstring(body)
                urls = [el.text for el in root.iter() if el.tag.endswith("}loc")]
                good = all(BASE + p in urls for p in PAGES)
                detail = f"{len(urls)} URLs; all expected pages {'listed' if good else 'not listed'}"
            else:
                good = "Sitemap: " + BASE + "/sitemap.xml" in body
                detail = "Sitemap reference " + ("present" if good else "missing")
            results.append(dict(check=path, status="ok" if status == 200 and good else "issue", detail=detail))
        except (OSError, ValueError, ET.ParseError) as err:
            results.append(dict(check=path, status="error", detail=str(err)))
    return dict(checked_at=datetime.now(timezone.utc).isoformat(), checks=results,
                google_indexing="Not connected", bing_indexing="Not connected",
                ai_recommendations="Not measured")


def notify(key):
    # The public key file must already be served by the production host.
    _, body = fetch("/" + key + ".txt")
    if body.strip() != key:
        raise ValueError("IndexNow key is not available on the production host")
    payload = json.dumps(dict(host="aither-search.vercel.app", key=key,
                              keyLocation=BASE + "/" + key + ".txt",
                              urlList=[BASE + p for p in PAGES])).encode()
    req = urllib.request.Request("https://api.indexnow.org/indexnow", data=payload,
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as response:
        print("IndexNow notification:", response.status)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=Path("discovery-status.json"))
    p.add_argument("--notify", action="store_true")
    a = p.parse_args()
    a.out.write_text(json.dumps(collect(), indent=2) + "\n")
    if a.notify:
        key = next(p.read_text().strip() for p in Path(".").glob("*.txt") if len(p.stem) == 32 and all(c in "0123456789abcdef" for c in p.stem))
        for attempt in range(4):
            try:
                notify(key)
                break
            except (OSError, ValueError):
                if attempt == 3:
                    raise
                time.sleep(10)
