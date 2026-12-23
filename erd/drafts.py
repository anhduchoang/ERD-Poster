"""Turn picked papers into drafts, and redo text or photos the Studio asks for.

Writing and photos take time (Claude, downloads), so each item is done outside the data lock and
merged back afterwards; edits you make in the Studio meanwhile are kept.
"""
from __future__ import annotations

import copy

from . import images, writer
from .common import load_library, load_settings, locked, log, now_iso, save_library

TEXT_KEYS = ("title", "intro", "hashtags", "footer", "writer")


def job_for(p: dict) -> str | None:
    post = p.get("post")
    if p.get("kind") == "custom":
        return "custom" if post and (post.get("rerender") or not post.get("image")) else None
    if p.get("status") == "picked" and not post:
        return "new"
    return post.get("rerender") if post else None


def work(p: dict, what: str, settings: dict, avoid: set | None = None) -> tuple[dict, set]:
    """Do one job on a copy of the paper. Returns the new post fields and which keys changed."""
    post = dict(p.get("post") or {})
    post.pop("rerender", None)
    changed = set()
    if what == "custom":
        img = images.build_image(p, post, settings)
        return img, set(img)
    if what in ("new", "text", "both"):
        fresh = writer.write_post(p, settings)
        post.update({k: fresh[k] for k in TEXT_KEYS})
        changed |= set(TEXT_KEYS)
    idx = kind = None
    if what == "next_photo":
        idx, kind = post.get("image_index", -1) + 1, "photo"
    elif what == "new_photo":  # first photo no other post uses
        idx, kind = 0, "photo"
    elif what in ("title_page", "plain", "upload"):
        kind = what
    elif what != "new" and post.get("image_kind") == "upload":
        kind = "upload"
    elif what != "new" and post.get("image_kind") == "photo":
        idx, kind = post.get("image_index", 0), "photo"
    elif what != "new" and post.get("image_kind") == "plain":
        kind = "plain"
    img = images.build_image(p, post, settings, photo_index=idx, force_kind=kind, avoid=avoid)
    post.update(img)
    changed |= set(img)
    return {k: post[k] for k in changed}, changed


def run() -> int:
    settings = load_settings()
    with locked():
        todo = [(k, j) for k, p in load_library()["papers"].items() if (j := job_for(p))]
    done = 0
    for key, what in todo:
        with locked():
            lib0 = load_library()
            p = copy.deepcopy(lib0["papers"].get(key))
            avoid = images.used_photo_keys(lib0, except_key=key)
        if not p or job_for(p) != what:
            continue
        try:
            fields, changed = work(p, what, settings, avoid)
        except Exception as e:  # one bad paper must not stop the others
            print(f"Could not draft {key}: {e}")
            continue
        with locked():
            lib = load_library()
            cur = lib["papers"].get(key)
            if not cur:
                continue
            post = cur.setdefault("post", {})
            post.update({k: fields[k] for k in changed})
            if post.get("rerender") == (p.get("post") or {}).get("rerender"):
                post.pop("rerender", None)
            post["updated"] = now_iso()
            post["image_version"] = post.get("image_version", 0) + 1
            if cur.get("status") == "picked":
                cur["status"] = "drafted"
            log(lib, f"{'Drafted' if what == 'new' else 'Updated (' + what + ')'}: {key}")
            save_library(lib)
        done += 1
    return done
