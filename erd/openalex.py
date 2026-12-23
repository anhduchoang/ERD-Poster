"""OpenAlex (and Crossref as a backup) lookups. Both are free; an OpenAlex key is optional."""
from __future__ import annotations

import html
import os
import re

from . import secrets
from .common import http_get, norm_doi, now_iso

API = "https://api.openalex.org"
SELECT = ",".join([
    "id", "doi", "title", "publication_date", "publication_year", "type", "authorships",
    "primary_location", "best_oa_location", "open_access", "abstract_inverted_index",
    "topics", "keywords", "cited_by_count", "language",
])


def _params(extra: dict) -> dict:
    p = dict(extra)
    key = secrets.get("OPENALEX_API_KEY")
    if key:
        p["api_key"] = key
    return p


def abstract_from_index(inv: dict | None) -> str:
    if not inv:
        return ""
    pos = []
    for word, idxs in inv.items():
        for i in idxs:
            pos.append((i, word))
    text = " ".join(w for _, w in sorted(pos))
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    # Many abstracts start with a heading word such as "Abstract".
    return re.sub(r"^\s*(abstract|summary)[:.\s]+", "", text, flags=re.I).strip()


def to_paper(w: dict, source: str) -> dict:
    loc = w.get("primary_location") or {}
    src = loc.get("source") or {}
    oa = w.get("best_oa_location") or {}
    authors = [a["author"]["display_name"] for a in (w.get("authorships") or []) if a.get("author")]
    return {
        "doi": norm_doi(w.get("doi")),
        "openalex": (w.get("id") or "").split("/")[-1],
        "title": html.unescape(re.sub(r"<[^>]+>", "", w.get("title") or "")).strip(),
        "authors": authors,
        "journal": src.get("display_name") or "",
        "issn": src.get("issn_l"),
        "year": w.get("publication_year"),
        "publication_date": w.get("publication_date"),
        "type": w.get("type"),
        "abstract": abstract_from_index(w.get("abstract_inverted_index")),
        "oa_status": (w.get("open_access") or {}).get("oa_status"),
        "is_oa": bool((w.get("open_access") or {}).get("is_oa")),
        "license": oa.get("license"),
        "pdf_url": oa.get("pdf_url"),
        "landing_url": loc.get("landing_page_url") or (f"https://doi.org/{norm_doi(w.get('doi'))}" if w.get("doi") else None),
        "topics": [t["display_name"] for t in (w.get("topics") or [])[:3]],
        "keywords": [k["display_name"] for k in (w.get("keywords") or [])[:6]],
        "cited_by": w.get("cited_by_count") or 0,
        "source": source,
        "added": now_iso(),
    }


def works(filters: list[str], *, search: str | None = None, sort: str | None = None, per_page: int = 100,
          pages: int = 1) -> list[dict]:
    out = []
    for page in range(1, pages + 1):
        params = {"filter": ",".join(filters), "per_page": per_page, "page": page, "select": SELECT}
        if search:
            params["search"] = search
        if sort:
            params["sort"] = sort
        r = http_get(f"{API}/works", _params(params))
        r.raise_for_status()
        res = r.json().get("results", [])
        out.extend(res)
        if len(res) < per_page:
            break
    return out


def by_doi(doi: str) -> dict | None:
    d = norm_doi(doi)
    if not d:
        return None
    r = http_get(f"{API}/works/doi:{d}", _params({"select": SELECT}))
    if r.status_code == 200:
        return to_paper(r.json(), "doi")
    return crossref_by_doi(d)


def crossref_by_doi(doi: str) -> dict | None:
    r = http_get(f"https://api.crossref.org/works/{doi}")
    if r.status_code != 200:
        return None
    m = r.json()["message"]
    abstract = html.unescape(re.sub(r"<[^>]+>", " ", m.get("abstract") or ""))
    abstract = re.sub(r"^\s*abstract\s*", "", re.sub(r"\s+", " ", abstract), flags=re.I).strip()
    date_parts = (m.get("published") or m.get("issued") or {}).get("date-parts", [[None]])[0]
    return {
        "doi": doi,
        "openalex": None,
        "title": (m.get("title") or [""])[0],
        "authors": [f"{a.get('given', '')} {a.get('family', '')}".strip() for a in m.get("author", [])],
        "journal": (m.get("container-title") or [""])[0],
        "issn": (m.get("ISSN") or [None])[0],
        "year": date_parts[0],
        "publication_date": "-".join(f"{p:02d}" if i else str(p) for i, p in enumerate(date_parts) if p),
        "type": m.get("type"),
        "abstract": abstract,
        "oa_status": None, "is_oa": False,
        "license": None, "pdf_url": None,
        "landing_url": f"https://doi.org/{doi}",
        "topics": [], "keywords": m.get("subject", [])[:6],
        "cited_by": m.get("is-referenced-by-count") or 0,
        "source": "doi", "added": now_iso(),
    }
