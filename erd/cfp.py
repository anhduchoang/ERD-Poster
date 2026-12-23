"""Call-for-papers scan (twice a month): reads journal pages listed in config/cfp_sources.yaml,
finds calls for papers / special issues, and records their title, link and deadlines in data/cfp.json.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import re
from urllib.parse import quote_plus, urljoin, urlparse

import yaml

from .common import CONFIG_DIR, DATA_DIR, http_get, now_iso

CFP_FILE = DATA_DIR / "cfp.json"
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"], 1)}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
MONTHS["sept"] = 9
_M = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
DATE_RES = [
    re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+{_M}\.?,?\s+(20\d\d)\b", re.I),        # 2 November 2026
    re.compile(rf"\b{_M}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(20\d\d)\b", re.I),        # November 2, 2026
    re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b"),                                            # 2026-11-02
]
DEADLINE_WORDS = re.compile(r"(deadline|due|submission|submit|closes|closing date|abstracts?|full papers?|manuscripts?)", re.I)


def load_sources() -> dict:
    return yaml.safe_load((CONFIG_DIR / "cfp_sources.yaml").read_text(encoding="utf-8"))


def load() -> dict:
    if CFP_FILE.exists():
        return json.loads(CFP_FILE.read_text(encoding="utf-8"))
    return {"calls": {}, "runs": []}


def save(db: dict) -> None:
    db["runs"] = db.get("runs", [])[-24:]
    CFP_FILE.write_text(json.dumps(db, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def text_of(page: str) -> str:
    page = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", page)
    page = re.sub(r"(?i)<br\s*/?>|</(p|li|div|h\d|tr)>", "\n", page)
    return html.unescape(re.sub(r"<[^>]+>", " ", page))


def find_dates(text: str) -> list[tuple[dt.date, str]]:
    """All dates in the text, each with the words just before it (to spot deadlines)."""
    out = []
    for rx in DATE_RES:
        for m in rx.finditer(text):
            g = m.groups()
            try:
                if rx is DATE_RES[2]:
                    d = dt.date(int(g[0]), int(g[1]), int(g[2]))
                elif rx is DATE_RES[0]:
                    d = dt.date(int(g[2]), MONTHS[g[1].lower()[:4] if g[1].lower().startswith("sept") else g[1].lower()[:3]], int(g[0]))
                else:
                    d = dt.date(int(g[2]), MONTHS[g[0].lower()[:4] if g[0].lower().startswith("sept") else g[0].lower()[:3]], int(g[1]))
            except (ValueError, KeyError):
                continue
            before = text[max(0, m.start() - 90): m.start()].split("\n")[-1]  # same line only
            out.append((d, re.sub(r"\s+", " ", before).strip()))
    return out


def deadlines(text: str, today: dt.date, months: int) -> list[dict]:
    limit = today + dt.timedelta(days=31 * months)
    seen, out = set(), []
    for d, before in find_dates(text):
        if d in seen or not DEADLINE_WORDS.search(before[-60:]):
            continue
        seen.add(d)
        label = "Manuscripts" if re.search(r"(full paper|manuscript|full submission)", before[-60:], re.I) else \
                "Abstracts" if re.search(r"(abstract|proposal)", before[-60:], re.I) else "Deadline"
        out.append({"date": d.isoformat(), "label": label, "future": today <= d <= limit})
    return sorted(out, key=lambda x: x["date"])


def candidate_links(page: str, base: str, keywords: list[str]) -> list[tuple[str, str]]:
    links = []
    host = urlparse(base).netloc
    for m in re.finditer(r'(?is)<a\b[^>]*href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', page):
        href, label = m.group(1), re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        url = urljoin(base, href)
        if urlparse(url).netloc != host or len(label) < 12:
            continue
        hay = f"{label} {href}".lower().replace("-", " ")
        if any(k in hay for k in keywords) or "/special_issues/" in href or "/updates/" in href:
            if url.rstrip("/") != base.rstrip("/") and (url, label) not in links:
                links.append((url, label))
    return links


def page_title(page: str) -> str:
    m = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", page) or re.search(r"(?is)<title[^>]*>(.*?)</title>", page)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))).strip() if m else ""


def run(today: dt.date | None = None) -> dict:
    cfg = load_sources()
    db = load()
    today = today or dt.date.today()
    run_log = {"at": now_iso(), "ok": [], "failed": []}
    for src in cfg["sources"]:
        url = src["url"].replace("{q}", quote_plus(f'"{src["journal"]}"'))
        try:
            r = http_get(url, timeout=40, retries=2, headers={"Accept": "text/html"})
            ok = r.status_code == 200 and "<a" in r.text
        except Exception as e:
            ok, r = False, None
            print(f"{src['journal']}: {e}")
        if not ok:
            run_log["failed"].append({"journal": src["journal"], "url": url, "status": getattr(r, "status_code", None)})
            continue
        found = 0
        for link, label in candidate_links(r.text, url, cfg["keywords"])[: cfg["max_calls_per_source"]]:
            key = hashlib.sha1(link.encode()).hexdigest()[:12]
            call = db["calls"].get(key)
            if call and call.get("checked") and call["checked"][:10] >= (today - dt.timedelta(days=30)).isoformat():
                call["last_seen"] = now_iso()
                found += 1
                continue
            try:
                d = http_get(link, timeout=40, retries=2)
                body = d.text if d.status_code == 200 else ""
            except Exception:
                body = ""
            text = text_of(body)
            # On a shared listing (Taylor & Francis), keep only calls that name this journal.
            if "{q}" in src["url"] and src["journal"].lower() not in text.lower():
                continue
            dls = deadlines(text, today, cfg["lookahead_months"])
            title = page_title(body) or label
            summary = " ".join(p.strip() for p in text.split("\n") if len(p.split()) > 25)[:600]
            db["calls"][key] = {
                **(call or {}), "id": key, "journal": src["journal"], "title": title[:200], "url": link,
                "deadlines": dls, "summary": summary, "checked": now_iso(), "last_seen": now_iso(),
                "first_seen": (call or {}).get("first_seen") or now_iso(), "status": (call or {}).get("status", "new"),
            }
            found += 1
        run_log["ok"].append({"journal": src["journal"], "url": url, "calls": found})
    # Calls whose every deadline has passed are closed.
    for c in db["calls"].values():
        future = [x for x in c.get("deadlines", []) if x["date"] >= today.isoformat()]
        c["open"] = bool(future) or not c.get("deadlines")
        c["next_deadline"] = future[0]["date"] if future else None
    db["runs"].append(run_log)
    db["updated"] = now_iso()
    save(db)
    print(f"Calls for papers: {len(run_log['ok'])} pages read, {len(run_log['failed'])} could not be read, "
          f"{sum(1 for c in db['calls'].values() if c['open'])} open calls on file.")
    return db
