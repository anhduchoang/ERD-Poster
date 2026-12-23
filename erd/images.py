"""Branded photos: one crimson frame with an open-licensed, non-AI photo (or a plain card) inside it.

Pictures never come from the paper itself (no title-page snapshots): only Wikimedia Commons and
Openverse photos under CC0, public domain, CC BY or CC BY-SA, with AI-made images filtered out.
"""
from __future__ import annotations

import html
import io
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .common import IMAGES_DIR, ROOT, http_get, slugify

AI_WORDS = ["ai-generated", "ai generated", "ai-art", "ai art", "midjourney", "dall-e", "dalle", "dall·e",
            "stable diffusion", "stablediffusion", "generative ai", "text-to-image", "adobe firefly",
            "flux.1", "imagen", "leonardo.ai", "made with ai", "artificial intelligence generated"]

FALLBACK_BOLD = ["/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVuSans-Bold.ttf"]
FALLBACK_SERIF = ["/System/Library/Fonts/Supplemental/Georgia Bold.ttf", "/Library/Fonts/Georgia Bold.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf", "DejaVuSerif-Bold.ttf"]
FALLBACK_REG = ["/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVuSans.ttf"]


def _font(path: str, fallbacks: list[str], size: int) -> ImageFont.FreeTypeFont:
    for f in [str(ROOT / path)] + fallbacks:
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _wrap(draw, text, font, width):
    lines, line = [], ""
    for word in text.split():
        test = f"{line} {word}".strip()
        if draw.textlength(test, font=font) <= width:
            line = test
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def _cover(img: Image.Image, w: int, h: int) -> Image.Image:
    img = img.convert("RGB")
    scale = max(w / img.width, h / img.height)
    img = img.resize((max(w, int(img.width * scale)), max(h, int(img.height * scale))), Image.LANCZOS)
    left, upper = (img.width - w) // 2, (img.height - h) // 3
    return img.crop((left, upper, left + w, upper + h))


# --- picture sources --------------------------------------------------------------------------

def _license_code(name: str) -> str | None:
    n = (name or "").lower().replace("-", " ").strip()
    if n.startswith("cc0") or "cc zero" in n:
        return "cc0"
    if "public domain" in n or n in ("pd", "pdm"):
        return "pdm"
    if n.startswith("cc by sa"):
        return "by-sa"
    if n.startswith("cc by") and "nc" not in n and "nd" not in n:
        return "by"
    return None


def _has_ai_words(*texts: str) -> bool:
    hay = " ".join(t or "" for t in texts).lower()
    return any(w in hay for w in AI_WORDS)


def commons_search(query: str, allowed: list[str], limit: int = 20) -> list[dict]:
    r = http_get("https://commons.wikimedia.org/w/api.php", {
        "action": "query", "format": "json", "generator": "search", "gsrsearch": f"{query} filetype:bitmap",
        "gsrnamespace": 6, "gsrlimit": limit, "prop": "imageinfo|categories", "cllimit": "max",
        "iiprop": "url|extmetadata|commonmetadata|timestamp", "iiurlwidth": 1400,
    })
    if r.status_code != 200:
        return []
    out = []
    for page in (r.json().get("query", {}).get("pages") or {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        cats = " ".join(c["title"] for c in page.get("categories", []))
        lic = _license_code(meta.get("LicenseShortName", {}).get("value", ""))
        desc = re.sub(r"<[^>]+>", "", meta.get("ImageDescription", {}).get("value", ""))
        if not lic or lic not in allowed or _has_ai_words(page.get("title", ""), desc, cats):
            continue
        common = {m["name"]: m.get("value") for m in info.get("commonmetadata") or [] if isinstance(m, dict)}
        has_camera = bool(common.get("Make") or common.get("Model"))
        if not has_camera and (info.get("timestamp") or "9999") >= "2022-01-01":
            continue  # no camera data and uploaded in the generative-AI era: skip
        artist = html.unescape(re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", ""))).strip() or "Unknown"
        out.append({
            "url": info.get("thumburl") or info.get("url"), "title": page.get("title", "").replace("File:", ""),
            "author": artist[:80], "license": meta.get("LicenseShortName", {}).get("value", lic),
            "source": "Wikimedia Commons", "source_url": info.get("descriptionurl"),
            "text": f"{page.get('title', '')} {desc} {cats}"[:600],
        })
    return out


def openverse_search(query: str, allowed: list[str], limit: int = 20) -> list[dict]:
    r = http_get("https://api.openverse.org/v1/images/", {
        "q": query, "license": ",".join(allowed), "source": "flickr,wikimedia", "page_size": limit,
        "mature": "false", "category": "photograph",
    })
    if r.status_code != 200:
        return []
    out = []
    for it in r.json().get("results", []):
        tags = " ".join(t.get("name", "") for t in it.get("tags") or [])
        if _has_ai_words(it.get("title", ""), tags):
            continue
        lic = it.get("license", "")
        out.append({
            "url": it.get("url"), "title": it.get("title") or "", "author": (it.get("creator") or "Unknown")[:80],
            "license": f"CC {lic.upper()} {it.get('license_version') or ''}".strip() if lic not in ("cc0", "pdm") else lic.upper(),
            "source": f"Openverse ({it.get('source')})", "source_url": it.get("foreign_landing_url"),
            "text": f"{it.get('title') or ''} {tags}"[:600],
        })
    return out


def photo_query(p: dict, settings: dict) -> str:
    hay = " ".join([p.get("title", "")] + p.get("keywords", []) + p.get("topics", [])).lower()
    for key, q in settings["images"]["photo_queries"].items():
        if key in hay:
            return q
    return settings["images"]["default_photo_query"]


# A photo must match the search words AND show something about education, and must not be
# about one of the off-topic subjects below (ships, courts, protests and the like).
EDU_WORDS = ["classroom", "class", "school", "schoolhouse", "student", "pupil", "teacher", "teaching", "lesson",
             "lecture", "university", "college", "library", "book", "reading", "learning", "education",
             "kindergarten", "preschool", "nursery", "blackboard", "chalkboard", "whiteboard", "homework", "study",
             "studying", "exam", "desk", "notebook", "pencil", "mathematics", "math", "maths", "science lab",
             "laboratory", "seminar", "tutor", "children", "child", "kids", "graduation", "laptop", "computer lab"]
OFF_TOPIC = ["courtroom", "court", "protest", "demonstration", "rally", "military", "army", "navy", "warship",
             "ship", "boat", "war", "soldier", "police", "prison", "jail", "weapon", "gun", "racism", "election",
             "campaign", "politic", "funeral", "cemetery", "accident", "fire", "flood", "church service", "nude",
             "beer", "bar", "casino", "parliament", "graffiti", "sign", "poster", "banner", "map", "chart of",
             "diagram", "logo", "screenshot", "document", "letter", "stamp", "coin"]
# No photos of buildings (Duc's rule): skip anything named as a building or an outside view,
# unless it clearly shows people or a room inside.
BUILDING_WORDS = ["building", "hall", "house", "facade", "façade", "exterior", "architecture", "tower", "dormitory",
                  "residence", "entrance", "gate", "campus", "aerial", "street", "avenue", "road", "plaza", "square",
                  "castle", "palace", "church", "cathedral", "museum", "station", "bridge", "skyline", "school building",
                  "schoolhouse", "historic district", "national register", "landmark", "construction"]
INSIDE_WORDS = ["classroom", "students", "pupils", "teacher", "teaching", "lesson", "interior", "inside", "desk",
                "blackboard", "chalkboard", "whiteboard", "lecture theatre", "lecture theater", "seminar room"]
ART_WORDS = ["painting", "abstract", "composition", "oil on canvas", "watercolour", "watercolor", "gouache", "artwork"]
_STOP = {"and", "the", "of", "in", "a", "for", "with", "on", "at", "abstract", "painting"}


def _has(text: str, word: str) -> bool:
    return re.search(r"\b" + re.escape(word) + r"(s|es)?\b", text) is not None


def _text(c: dict) -> str:
    text = " ".join(str(c.get(k) or "") for k in ("title", "text")).lower().replace("_", " ")
    return re.sub(r"\.(jpe?g|png|gif|tiff?|webp)\b", " ", text)


def is_building(c: dict) -> bool:
    """Judged on the picture's own title (descriptions often mention classrooms inside a building),
    plus clear outside-view words anywhere in its description or categories."""
    title = _text({"title": c.get("title")})
    if any(_has(title, w) for w in BUILDING_WORDS) and not any(_has(title, w) for w in INSIDE_WORDS):
        return True
    text = _text(c)
    return any(w in text for w in ("exterior", "façade", "facade", "category:buildings", "buildings in ", "aerial view"))


def relevant(c: dict, query: str) -> bool:
    """Strict check on a photo's own title, tags, description and categories."""
    if c.get("art"):
        return relevant_art(c)
    text = _text(c)
    words = [w for w in re.findall(r"[a-z]+", query.lower()) if w not in _STOP]
    if words and not any(_has(text, w) for w in words):
        return False
    if not any(_has(text, w) for w in EDU_WORDS):
        return False
    if is_building(c):
        return False
    return not any(_has(text, w) for w in OFF_TOPIC)


def relevant_art(c: dict) -> bool:
    """An abstract painting: named as a painting or abstract work, not a photo of a place."""
    text = _text(c)
    if not any(_has(text, w) for w in ART_WORDS):
        return False
    if is_building(c) or any(_has(text, w) for w in ["photograph", "photo of", "portrait", "nude", "war", "battle",
                                                       "crucifixion", "religious", "flag", "poster", "logo"]):
        return False
    return not any(_has(text, w) for w in OFF_TOPIC if w not in ("sign", "chart of", "diagram"))


def art_query(p: dict, settings: dict) -> str:
    hay = " ".join([p.get("title", "")] + p.get("keywords", []) + p.get("topics", [])).lower()
    for key, q in (settings["images"].get("art_queries") or {}).items():
        if key in hay:
            return q
    return settings["images"].get("default_art_query", "abstract painting")


def find_art(p: dict, settings: dict) -> list[dict]:
    """Open-licensed abstract paintings from Wikimedia Commons (same licence and AI checks as photos)."""
    allowed = settings["images"]["allowed_licenses"]
    out, seen = [], set()
    for query in dict.fromkeys([art_query(p, settings), settings["images"].get("default_art_query", "abstract painting")]):
        try:
            got = commons_search(query, allowed, 40)
        except Exception as e:
            print(f"Painting search failed: {e}")
            continue
        for c in got:
            c.update({"art": True, "query": query})
            k = photo_key(c)
            if k & seen or not relevant_art(c):
                continue
            seen |= k
            out.append(c)
    return out


EXTRA_QUERIES = ["classroom", "students learning", "teacher teaching", "pupils classroom", "students studying",
                 "library books", "university students", "children school", "lecture theatre", "notebook pencil"]


def photo_key(c: dict) -> set[str]:
    """Ways to recognise the same picture: its page, its file and its normalised title
    (Openverse also lists Wikimedia files, so one photo can arrive twice)."""
    keys = {k for k in (c.get("source_url"), c.get("url")) if k}
    t = re.sub(r"\.(jpe?g|png|gif|tiff?|webp)$", "", (c.get("title") or "").lower()).strip()
    t = re.sub(r"[^a-z0-9]+", " ", t).strip()
    if len(t) >= 8:
        keys.add("title:" + t)
        # Photo series ("Hunt Hall ... 01", "... 02") count as the same picture.
        series = re.sub(r"\s+", " ", re.sub(r"\d+", " ", t)).strip()
        if len(series) >= 12:
            keys.add("series:" + series)
    return keys


def used_photo_keys(lib: dict, except_key: str | None = None) -> set[str]:
    """Every photo already in use by another post (drafts, approved, posted, custom posts)."""
    used = set()
    for key, q in lib.get("papers", {}).items():
        po = q.get("post") or {}
        if key == except_key or po.get("image_kind") != "photo":
            continue
        used |= set(po.get("image_keys") or [])
        if po.get("image_source_url"):
            used.add(po["image_source_url"])
        cands, i = po.get("image_candidates") or [], po.get("image_index")
        if not po.get("image_keys") and isinstance(i, int) and 0 <= i < len(cands):
            used |= photo_key(cands[i])  # posts made before keys were stored
    return used


def find_photos(p: dict, settings: dict, more: bool = False) -> list[dict]:
    q = photo_query(p, settings)
    allowed = settings["images"]["allowed_licenses"]
    queries = [q] if not more else [x for x in EXTRA_QUERIES if x != q]
    found, seen = [], set()
    for query in queries:
        for src in settings["images"]["photo_sources"]:
            try:
                got = commons_search(query, allowed, 30) if src == "wikimedia" else openverse_search(query, allowed, 30)
            except Exception as e:
                print(f"Photo search {src} failed: {e}")
                continue
            for c in got:
                k = photo_key(c)
                if k & seen or not relevant(c, query):
                    continue
                c["query"] = query
                seen |= k
                found.append(c)
        if more and len(found) >= 60:
            break
    return found


def fetch_image(url: str) -> Image.Image | None:
    try:
        r = http_get(url, timeout=60)
        if r.status_code == 200:
            return Image.open(io.BytesIO(r.content)).convert("RGB")
    except Exception as e:
        print(f"Image download failed: {e}")
    return None


# --- the frame ---------------------------------------------------------------------------------

PIC_BOTTOMS = [800, 760, 720, 680, 640, 600, 560, 520]
TITLE_GAP = 108          # space under the picture for the gold quote mark before the title


def fit_title(measure, title: str, bold, max_w: int, H: int, meta_count: int):
    """Choose a font size and picture height so the WHOLE title fits; nothing is ever cut.

    Prefers a big picture and a readable size; shrinks the picture before going below 40 px.
    Returns (lines, size, pic_bottom).
    """
    title = " ".join((title or "").split())
    bottom_limit = H - 110                      # room left for the credit line
    meta_h = 16 + 38 * meta_count
    for min_size in (40, 26):
        for pic_bottom in PIC_BOTTOMS:
            for size in range(62, min_size - 1, -2):
                lines = _wrap_m(measure, title, bold(size), max_w)
                if pic_bottom + TITLE_GAP + len(lines) * int(size * 1.18) + meta_h <= bottom_limit:
                    return lines, size, pic_bottom
    return _wrap_m(measure, title, bold(24), max_w), 24, PIC_BOTTOMS[-1]


def _wrap_m(measure, text, font, width):
    lines, line = [], ""
    for word in text.split():
        test = f"{line} {word}".strip()
        if measure(test, font) <= width or not line:
            line = test
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


_LOGO_CACHE: dict = {}


def _logo(size: int) -> Image.Image | None:
    """The Page's avatar (assets/logo.png), as a circle with a thin gold ring."""
    if size in _LOGO_CACHE:
        return _LOGO_CACHE[size]
    path = ROOT / "assets" / "logo.png"
    if not path.exists():
        return None
    big = size * 4
    logo = Image.open(path).convert("RGB").resize((big, big), Image.LANCZOS)
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, big - 1, big - 1), fill=255)
    out = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    out.paste(logo, (0, 0), mask)
    ImageDraw.Draw(out).ellipse((6, 6, big - 7, big - 7), outline=(248, 196, 88, 255), width=12)
    _LOGO_CACHE[size] = out.resize((size, size), Image.LANCZOS)
    return _LOGO_CACHE[size]


def render(settings: dict, *, title: str, meta: str, credit: str, badge: str, kind: str,
           picture: Image.Image | None, out: Path) -> Path:
    """The frame, matched to the Page's logo: deep crimson, gold quote marks, cream serif title."""
    b = settings["brand"]
    W, H = b["width"], b["height"]
    crimson, dark, gold, cream = (_hex(b[k]) for k in ("crimson", "crimson_dark", "yellow", "white"))
    img = Image.new("RGB", (W, H), crimson)
    d = ImageDraw.Draw(img)
    serif = lambda s: _font(b.get("font_serif", ""), FALLBACK_SERIF, s)
    sans_b = lambda s: _font(b["font_bold"], FALLBACK_BOLD, s)
    reg = lambda s: _font(b["font_regular"], FALLBACK_REG, s)
    M = 60
    max_w = W - 2 * M
    meta_f = reg(28)
    meta_lines = _wrap(d, meta, meta_f, max_w)[:2] if meta else []
    title_lines, size, pic_bottom = fit_title(lambda t, f: d.textlength(t, font=f), title, serif, max_w,
                                              H, len(meta_lines))

    # Header: the avatar and the name in the logo's cream serif
    top = 168
    logo = _logo(104)
    x = M
    if logo is not None:
        img.paste(logo, (M, 32), logo)
        x = M + 104 + 24
    d.text((x, 84), settings["site_name"], font=serif(44), fill=cream, anchor="lm")

    # Picture across the full width, with the yellow line under it (the earlier layout)
    area_w, area_h = W, pic_bottom - top
    d.rectangle((0, top, W, pic_bottom), fill=dark)
    if picture is not None:
        img.paste(_cover(picture, area_w, area_h), (0, top))
        grad = Image.new("L", (1, 120))  # darken the bottom edge slightly so the line reads cleanly
        for yy in range(120):
            grad.putpixel((0, yy), int(150 * yy / 119))
        img.paste(Image.new("RGB", (W, 120), dark), (0, pic_bottom - 120), grad.resize((W, 120)))
    else:
        card = Image.new("RGB", (area_w, area_h), dark)  # quiet diagonal pattern for the plain card
        cd = ImageDraw.Draw(card)
        for i in range(-area_h, area_w, 46):
            cd.line((i, area_h, i + area_h, 0), fill=tuple(min(255, c + 12) for c in dark), width=3)
        img.paste(card, (0, top))
        d.text((W // 2, (top + pic_bottom) // 2 + 40), "\u201C", font=serif(300), fill=crimson, anchor="mm")
    d.rectangle((0, pic_bottom, W, pic_bottom + 8), fill=gold)

    # Badge on the picture
    if badge:
        bf = sans_b(26)
        tw = d.textlength(badge, font=bf)
        d.rounded_rectangle((M, top + 26, M + tw + 34, top + 74), radius=10, fill=gold)
        d.text((M + 17, top + 50), badge, font=bf, fill=crimson, anchor="lm")

    # Yellow opening quote, then the whole paper title and the lines below it in white
    d.text((M - 4, pic_bottom + 22), "\u201C", font=serif(110), fill=gold)
    tf, lh = serif(size), int(size * 1.18)
    y = pic_bottom + TITLE_GAP
    for line in title_lines:
        d.text((M, y), line, font=tf, fill=cream)
        y += lh
    y += 16
    for ml in meta_lines:
        d.text((M, y), ml, font=meta_f, fill=cream)
        y += 38

    # Credit line
    cf = reg(19)
    credit_lines = _wrap(d, credit, cf, max_w)[:2]
    cy = H - 36 - 25 * len(credit_lines)
    for cl in credit_lines:
        d.text((M, cy), cl, font=cf, fill=cream)
        cy += 25

    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, "JPEG", quality=90)
    return out


def badge_for(p: dict) -> str:
    if p.get("source") == "older":
        return "MODERN CLASSIC"
    if p.get("type") == "review":
        return "RESEARCH REVIEW"
    return "NEW STUDY"


def paper_title(p: dict) -> str:
    """The paper's own full title, as published (the post's catchy title stays in the caption)."""
    return " ".join((p.get("title") or "").split()).rstrip(".")


def build_image(p: dict, post: dict, settings: dict, *, photo_index: int | None = None,
                force_kind: str | None = None, avoid: set[str] | None = None) -> dict:
    """Make the framed photo for a post and return the image fields to store with it.

    `avoid` holds photos other posts already use; a photo is never used twice.
    """
    if p.get("kind") == "custom":
        return build_custom_image(p, post, settings)
    avoid = avoid or set()
    meta = f"{p.get('journal', '')} · {p.get('year', '')}".strip(" ·")
    name = f"{slugify(p['doi'], 60)}.jpg"
    out = IMAGES_DIR / name
    cands = post.get("image_candidates")
    title = paper_title(p)

    if force_kind == "upload" and post.get("custom_image") and (ROOT / post["custom_image"]).exists():
        try:
            pic = Image.open(ROOT / post["custom_image"]).convert("RGB")
            credit = post.get("photo_credit") or settings["site_name"]
            render(settings, title=title, meta=meta, credit=credit, badge=badge_for(p), kind="photo",
                   picture=pic, out=out)
            return {"image": f"images/{name}", "image_kind": "upload", "image_credit": credit,
                    "image_source_url": None, "image_keys": [], "image_candidates": cands or []}
        except Exception as e:
            print(f"Your photo could not be used: {e}")

    if force_kind in (None, "photo", "title_page"):
        if cands is None:
            cands = find_photos(p, settings)
        start = photo_index or 0
        for attempt in (0, 1, 2):
            for i in range(start, len(cands)):
                c = cands[i]
                if photo_key(c) & avoid:
                    continue  # another post already uses this picture
                if not relevant(c, c.get("query") or photo_query(p, settings)):
                    continue  # off topic or a building (checked again for pictures found earlier)
                pic = fetch_image(c["url"])
                if pic is None:
                    continue
                what = "Painting" if c.get("art") else "Photo"
                credit = f"{what}: {c['author']}, {c['license']}, via {c['source']}."
                render(settings, title=title, meta=meta, credit=credit, badge=badge_for(p),
                       kind="photo", picture=pic, out=out)
                return {"image": f"images/{name}", "image_kind": "photo", "image_credit": credit,
                        "image_index": i, "image_source_url": c.get("source_url"), "image_is_art": bool(c.get("art")),
                        "image_keys": sorted(photo_key(c)), "image_candidates": cands}
            # all used up: search more widely once, then try abstract paintings, then the plain card
            start = len(cands)
            known = set().union(*[photo_key(c) for c in cands]) if cands else set()
            if attempt == 0:
                more = find_photos(p, settings, more=True)
            elif attempt == 1:
                more = find_art(p, settings)
            else:
                break
            cands = cands + [c for c in more if not (photo_key(c) & known)]

    credit = "Educational Research Digest"
    render(settings, title=title, meta=meta, credit=credit, badge=badge_for(p), kind="plain",
           picture=None, out=out)
    return {"image": f"images/{name}", "image_kind": "plain", "image_credit": credit, "image_candidates": cands or [],
            "image_keys": []}


def build_custom_image(p: dict, post: dict, settings: dict) -> dict:
    """Custom posts (events, calls for papers): same frame, your own photo or a plain card."""
    name = f"{slugify(p['id'], 60)}.jpg"
    pic = None
    if post.get("custom_image") and (ROOT / post["custom_image"]).exists():
        try:
            pic = Image.open(ROOT / post["custom_image"]).convert("RGB")
        except Exception as e:
            print(f"Custom photo unreadable: {e}")
    credit = post.get("photo_credit") or settings["site_name"]
    render(settings, title=post["title"], meta=post.get("meta_line", ""), credit=credit,
           badge=(post.get("badge") or "EVENT").upper(), kind="photo" if pic else "plain", picture=pic,
           out=IMAGES_DIR / name)
    return {"image": f"images/{name}", "image_kind": "custom_photo" if pic else "plain", "image_credit": credit}
