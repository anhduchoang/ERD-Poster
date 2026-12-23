"""Weekly scan: new papers from the journal list plus a few well-cited older ones."""
from __future__ import annotations

import datetime as dt
import hashlib
import math

from . import openalex
from .common import TAKEN, load_journals, load_library, load_settings, locked, log, save_library, tz, week_key, week_monday


def _focus_hits(p: dict, focus: list[str]) -> int:
    hay = " ".join([p["title"], p["abstract"], " ".join(p["keywords"]), " ".join(p["topics"])]).lower()
    return sum(1 for k in focus if k.lower() in hay)


def score(p: dict, weight: float, focus: list[str]) -> float:
    s = weight
    s += 0.6 * math.log1p(p.get("cited_by") or 0)
    s += 0.5 if p.get("is_oa") else 0
    s += 0.8 * _focus_hits(p, focus)
    s += 0.3 if p.get("type") == "review" else 0
    return round(s, 3)


def slots_for(settings: dict, now: dt.datetime | None = None) -> tuple[str, list[str]]:
    """Pick the target week and its publish slots (ISO datetimes in local time) still in the future."""
    zone = tz(settings)
    now = now or dt.datetime.now(zone)
    for add in (0, 7):
        day = now.date() + dt.timedelta(days=add)
        key = week_key(day)
        monday = week_monday(key)
        out = []
        for s in settings["schedule"]["slots"]:
            hh, mm = map(int, s["time"].split(":"))
            when = dt.datetime.combine(monday + dt.timedelta(days=s["weekday"]), dt.time(hh, mm), zone)
            if when > now + dt.timedelta(hours=1):
                out.append(when.isoformat())
        if len(out) >= 3:
            return key, out
    return key, out


def run(now: dt.datetime | None = None) -> str:
    settings = load_settings()
    cfg = settings["scan"]
    journals = load_journals()
    weight = {j["issn"]: float(j.get("weight", 1.0)) for j in journals}
    issns = "|".join(j["issn"] for j in journals)
    zone = tz(settings)
    now = now or dt.datetime.now(zone)
    today = now.date()

    base = [f"primary_location.source.issn:{issns}", f"type:{'|'.join(cfg['types'])}"]
    if cfg.get("require_abstract", True):
        base.append("has_abstract:true")

    recent = openalex.works(base + [
        f"from_publication_date:{today - dt.timedelta(days=cfg['window_days'])}",
        f"to_publication_date:{today}",
    ], per_page=200, pages=3)
    older = openalex.works(base + [
        f"from_publication_date:{today.replace(year=today.year - cfg['older_max_years'])}",
        f"to_publication_date:{today.replace(year=today.year - cfg['older_min_years'])}",
    ], sort="cited_by_count:desc", per_page=100)
    with locked():
        return _merge(settings, cfg, weight, recent, older, now)


def _merge(settings, cfg, weight, recent, older, now) -> str:
    lib = load_library()
    papers = lib["papers"]
    # Last week's unpicked suggestions go to the backlog.
    for p in papers.values():
        if p.get("status") == "suggested":
            p["status"] = "backlog"

    def fresh(items, source):
        out = []
        for w in items:
            p = openalex.to_paper(w, source)
            if not p["doi"] or not p["title"]:
                continue
            old = papers.get(p["doi"])
            if old and old.get("status") in TAKEN | {"backlog"}:
                continue
            p["score"] = score(p, weight.get(p["issn"], 1.0), cfg["focus_keywords"])
            out.append(p)
        return out

    new_list = sorted(fresh(recent, "scan"), key=lambda p: -p["score"])
    # Older papers: rotate through the top-cited ones so each week brings different classics.
    old_pool = fresh(older, "older")[:50]
    key, slots = slots_for(settings, now)
    seed = int(hashlib.sha1(key.encode()).hexdigest(), 16)
    old_pick = []
    if old_pool:
        for i in range(cfg["older_papers"]):
            cand = old_pool[(seed + i * 7) % len(old_pool)]
            if cand not in old_pick:
                old_pick.append(cand)

    n_new = max(0, cfg["max_candidates"] - len(old_pick))
    chosen = new_list[:n_new] + old_pick
    # Proposed days: the best new papers fill the slots, and the last slot of the week
    # goes to an older classic when there is one.
    proposed = {}
    new_slots = slots[:-1] if (old_pick and len(slots) > 1) else slots
    for s, p in zip(new_slots, new_list[:n_new]):
        proposed[p["doi"]] = s
    if old_pick and len(slots) > 1:
        proposed[old_pick[0]["doi"]] = slots[-1]

    candidates = []
    for p in chosen:
        p["status"] = "suggested"
        p["week"] = key
        p["proposed_date"] = proposed.get(p["doi"])
        papers[p["doi"]] = {**papers.get(p["doi"], {}), **p}
        candidates.append(p["doi"])

    lib["weeks"][key] = {"candidates": candidates, "slots": slots, "scanned": now.isoformat(), "confirmed": False}
    log(lib, f"Scan {key}: {len(recent)} recent works found, {len(candidates)} suggested ({len(old_pick)} older).")
    save_library(lib)
    return key
