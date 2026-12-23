"""Command line: python -m erd scan | draft | cfp | add-doi DOI | suggest WORDS"""
from __future__ import annotations

import argparse
import getpass
import shutil
import subprocess

from . import cfp, drafts, openalex, scan, secrets
from .common import TAKEN, load_library, load_settings, locked, log, norm_doi, save_library, tz, week_key
from .scan import score, slots_for


def notify(title: str, text: str) -> None:
    """A macOS notification (no-op elsewhere)."""
    if shutil.which("osascript"):
        safe = lambda t: t.replace("\\", "").replace('"', "'")
        subprocess.run(["osascript", "-e", f'display notification "{safe(text)}" with title "{safe(title)}"'], check=False)


def add_doi(doi: str, where: str) -> None:
    with locked():
        _add_doi(doi, where)


def _add_doi(doi: str, where: str) -> None:
    settings = load_settings()
    lib = load_library()
    d = norm_doi(doi)
    if not d:
        raise SystemExit(f"Not a DOI: {doi}")
    old = lib["papers"].get(d)
    if old and old.get("status") in TAKEN:
        print(f"Already in use ({old['status']}): {d}")
        return
    p = openalex.by_doi(d)
    if not p:
        raise SystemExit(f"Could not find {d} in OpenAlex or Crossref")
    p["score"] = score(p, 1.0, settings["scan"]["focus_keywords"])
    if where == "week":
        key, slots = slots_for(settings)
        used = {x.get("proposed_date") for x in lib["papers"].values() if x.get("week") == key and x.get("status") in TAKEN}
        p["week"], p["status"] = key, "picked"
        p["proposed_date"] = next((s for s in slots if s not in used), slots[-1] if slots else None)
    else:
        p["status"] = "backlog"
    lib["papers"][d] = {**(old or {}), **p}
    log(lib, f"Added by DOI ({where}): {d}")
    save_library(lib)


def suggest(words: str, issn: str | None, year_from: int | None, n: int) -> list[dict]:
    filters = ["has_abstract:true", "type:article|review"]
    if issn:
        filters.append(f"primary_location.source.issn:{issn}")
    if year_from:
        filters.append(f"from_publication_date:{year_from}-01-01")
    lib = load_library()
    out = []
    for w in openalex.works(filters, search=words or None, sort=None if words else "cited_by_count:desc", per_page=n):
        p = openalex.to_paper(w, "search")
        if p["doi"] and lib["papers"].get(p["doi"], {}).get("status") not in TAKEN:
            out.append(p)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(prog="erd")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("scan")
    sp.add_argument("--notify", action="store_true", help="show a Mac notification when done")
    sub.add_parser("draft")
    cp = sub.add_parser("cfp")
    cp.add_argument("--notify", action="store_true")
    sub.add_parser("serve", help="run the Studio at http://127.0.0.1:8765")
    sc = sub.add_parser("secret", help="save a secret in the macOS Keychain")
    sc.add_argument("action", choices=["set", "delete", "check"])
    sc.add_argument("name", nargs="?", choices=secrets.NAMES)

    a = sub.add_parser("add-doi")
    a.add_argument("doi")
    a.add_argument("--to", choices=["week", "backlog"], default="week")
    s = sub.add_parser("suggest")
    s.add_argument("words", nargs="?", default="")
    s.add_argument("--issn")
    s.add_argument("--from-year", type=int)
    s.add_argument("--n", type=int, default=15)
    s.add_argument("--save", action="store_true", help="put the results in the backlog")
    args = ap.parse_args()

    if args.cmd == "scan":
        key = scan.run()
        n = len(load_library()["weeks"].get(key, {}).get("candidates", []))
        print(key)
        if getattr(args, "notify", False):
            notify("Educational Research Digest", f"{n} papers suggested for {key}. Open the Studio to pick this week's posts.")
    elif args.cmd == "serve":
        from . import serve
        serve.main()
    elif args.cmd == "secret":
        if args.action == "check":
            for nm in secrets.NAMES:
                print(f"{nm}: {'saved' if secrets.get(nm) else 'not set'}")
        elif not args.name:
            raise SystemExit("Name the secret, for example: digest secret set OPENALEX_API_KEY")
        elif args.action == "delete":
            secrets.delete(args.name)
            print(f"Removed {args.name}")
        else:
            value = getpass.getpass(f"Paste {args.name} (it will not show): ").strip()
            if value:
                secrets.put(args.name, value)
                print(f"Saved {args.name} in the Keychain")
    elif args.cmd == "draft":
        print(f"{drafts.run()} drafts made or updated")
    elif args.cmd == "cfp":
        db = cfp.run()
        if getattr(args, "notify", False):
            n = sum(1 for c in db["calls"].values() if c.get("open") and c.get("first_seen", "")[:10] == db["updated"][:10])
            notify("Educational Research Digest", f"Calls for papers checked: {n} new open calls.")
    elif args.cmd == "add-doi":
        add_doi(args.doi, args.to)
    elif args.cmd == "suggest":
        res = suggest(args.words, args.issn, args.from_year, args.n)
        for p in res:
            print(f"{p['year']}  {p['journal'][:30]:30}  {p['title'][:80]}  https://doi.org/{p['doi']}")
        if args.save:
            with locked():
                lib = load_library()
                for p in res:
                    p["status"] = "backlog"
                    lib["papers"].setdefault(p["doi"], p)
                log(lib, f"Search '{args.words}' saved {len(res)} papers to the backlog")
                save_library(lib)


if __name__ == "__main__":
    main()
