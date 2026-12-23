"""Shared helpers: paths, config, the library file, HTTP and dates.

Educational Research Digest tool. Author: Anh-Duc Hoang (A.-D. Hoang).
"""
from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import json
import os
import re
import time
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
IMAGES_DIR = ROOT / "images"
LIBRARY = DATA_DIR / "library.json"

# Statuses a paper moves through.
STATUSES = ["suggested", "picked", "drafted", "approved", "scheduled", "posted", "backlog", "rejected"]
# Statuses that mean "this paper is already in use", so the scan never suggests it again.
TAKEN = {"picked", "drafted", "approved", "scheduled", "posted", "rejected"}


def user_agent() -> str:
    return "EducationalResearchDigest/1.0 (desktop tool; python-requests)"


def load_settings() -> dict:
    return yaml.safe_load((CONFIG_DIR / "settings.yaml").read_text(encoding="utf-8"))


def load_journals() -> list[dict]:
    return yaml.safe_load((CONFIG_DIR / "journals.yaml").read_text(encoding="utf-8"))["journals"]


def norm_doi(doi: str | None) -> str | None:
    """Lower-case bare DOI (10.xxxx/...), the key used everywhere for the already-shared check."""
    if not doi:
        return None
    doi = doi.strip().lower()
    doi = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", doi)
    doi = re.sub(r"^doi:\s*", "", doi)
    return doi if doi.startswith("10.") else None


@contextlib.contextmanager
def locked():
    """One writer at a time: the Studio server, scheduled jobs and manual runs all take this lock
    around read-change-write of the data files."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(DATA_DIR / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def load_library() -> dict:
    if LIBRARY.exists():
        lib = json.loads(LIBRARY.read_text(encoding="utf-8"))
    else:
        lib = {}
    lib.setdefault("papers", {})
    lib.setdefault("weeks", {})
    lib.setdefault("log", [])
    return lib


def save_library(lib: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    lib["updated"] = now_iso()
    lib["log"] = lib.get("log", [])[-200:]
    LIBRARY.write_text(json.dumps(lib, ensure_ascii=False, indent=1, sort_keys=False) + "\n", encoding="utf-8")


def log(lib: dict, msg: str) -> None:
    lib.setdefault("log", []).append({"at": now_iso(), "msg": msg})
    print(msg)


def tz(settings: dict) -> dt.timezone:
    sign, hh, mm = re.match(r"([+-])(\d\d):(\d\d)", settings.get("timezone_offset", "+07:00")).groups()
    delta = dt.timedelta(hours=int(hh), minutes=int(mm))
    return dt.timezone(delta if sign == "+" else -delta)


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def week_key(day: dt.date) -> str:
    y, w, _ = day.isocalendar()
    return f"{y}-W{w:02d}"


def week_monday(key: str) -> dt.date:
    y, w = key.split("-W")
    return dt.date.fromisocalendar(int(y), int(w), 1)


_session = requests.Session()


def http_get(url: str, params: dict | None = None, *, timeout: int = 30, retries: int = 3, **kw) -> requests.Response:
    headers = {"User-Agent": user_agent(), **kw.pop("headers", {})}
    last = None
    for attempt in range(retries):
        try:
            r = _session.get(url, params=params, headers=headers, timeout=timeout, **kw)
            if r.status_code in (429, 500, 502, 503, 504):
                last = r
                time.sleep(2 * (attempt + 1))
                continue
            return r
        except requests.RequestException as e:  # network hiccup
            last = e
            time.sleep(2 * (attempt + 1))
    if isinstance(last, requests.Response):
        return last
    raise RuntimeError(f"GET failed: {url}: {last}")


def slugify(text: str, n: int = 50) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:n].strip("-") or "post"
