"""Post text: title, 200-400 word introduction and hashtags.

The default writer is Google Gemini (free tier) when the GEMINI_API_KEY secret is set. Without a
key, or if Gemini fails or gives an answer that is too short or too long, the template writer
(built only from the paper's abstract) is used instead, so a draft is always made. A "claude"
writer (Claude Code's command line) also exists for running the tool on a computer.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import requests

from . import secrets

# --- sentence handling ----------------------------------------------------------------------

_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9“\"(])")
_LABEL = re.compile(r"^(background|purpose|aims?|objectives?|methods?|design|results?|findings|conclusions?|"
                    r"implications?|originality|value|context|approach|limitations?)\s*[:.]\s*", re.I)
# Structured-abstract headings that lost their colon: "Methods Using a design ..."
_LABEL_BARE = re.compile(r"^(Background|Purpose|Aims?|Objectives?|Methods?|Design|Results?|Findings|Conclusions?|"
                         r"Implications?|Context|Approach|Introduction|Discussion)\s+(?=[A-Z])")

ROLE_WORDS = {
    "aim": ["this study", "this paper", "this article", "we examine", "we investigate", "we explore", "aim",
            "purpose", "we ask", "investigat", "examin", "explor", "this review", "we propose", "we develop"],
    "method": ["participants", "sample", "survey", "interview", "data from", "using", "randomi", "experiment",
               "meta-analy", "longitudinal", "quasi", "we analy", "were collected", "students in", "teachers in",
               "studies", "n =", "mixed-method", "case study", "regression", "multilevel"],
    "finding": ["result", "found", "find", "show", "indicat", "reveal", "suggest", "associated", "effect",
                "significant", "predict", "higher", "lower", "improv", "increase", "decrease"],
    "implication": ["implication", "practice", "policy", "practitioners", "teachers should", "recommend",
                    "inform", "future research", "we discuss", "we conclude", "important for"],
}


def sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text or "").strip()
    out = []
    for s in _SPLIT.split(text):
        s = _LABEL_BARE.sub("", _LABEL.sub("", s.strip()))
        if len(s.split()) >= 5 and not re.search(r"(©|copyright|all rights reserved|elsevier|published by)", s, re.I):
            out.append(s)
    return out


def role(s: str) -> str:
    low = s.lower()
    scores = {r: sum(low.count(w) for w in ws) for r, ws in ROLE_WORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] else "other"


def third_person(s: str) -> str:
    """'We found that our ...' -> 'The authors found that their ...'"""
    s = re.sub(r"^We\b", "The authors", s)
    s = re.sub(r"\bwe\b", "the authors", s)
    s = re.sub(r"\bOur\b", "Their", s)
    s = re.sub(r"\bour\b", "their", s)
    s = re.sub(r"\bus\b", "them", s)
    return s


def words(text: str) -> int:
    return len(re.findall(r"\b[\w’'-]+\b", text))


# --- titles and hashtags --------------------------------------------------------------------

def make_title(p: dict) -> str:
    t = re.sub(r"\s+", " ", p["title"]).strip().rstrip(".")
    if t.endswith("?"):
        return t
    if ":" in t:
        head, tail = [x.strip() for x in t.split(":", 1)]
        if 2 <= len(head.split()) <= 9:
            return f"{head}: what the research says"
        t = tail if 3 <= len(tail.split()) <= 14 else t
    if p.get("source") == "older":
        return f"A modern classic: {t}"
    if p.get("type") == "review":
        return f"What the evidence says: {t}"
    return f"New research: {t}"


def camel(tag: str) -> str:
    parts = re.findall(r"[A-Za-z0-9]+", tag)
    return "#" + "".join(w if w.isupper() else w.capitalize() for w in parts)


def make_hashtags(p: dict, settings: dict) -> list[str]:
    fixed = list(settings["writing"]["fixed_hashtags"])
    pool = []
    for k in p.get("keywords", []) + p.get("topics", []):
        tag = camel(k)
        if 4 <= len(tag) <= 30 and tag.lower() not in [x.lower() for x in pool + fixed]:
            pool.append(tag)
    return fixed + pool[: settings["writing"]["max_topic_hashtags"]]


# --- the template writer -------------------------------------------------------------------

def authors_line(authors: list[str]) -> str:
    if not authors:
        return "The authors"
    last = [a.split()[-1] for a in authors]
    if len(last) == 1:
        return last[0]
    if len(last) == 2:
        return f"{last[0]} and {last[1]}"
    return f"{last[0]} and colleagues"


ORDER = ["aim", "method", "finding", "implication"]
LEADS = {"method": "How the study worked: ", "finding": "What they found: ", "implication": "Why it matters: "}


def template_intro(p: dict, settings: dict) -> str:
    """Keep the abstract's own order (so the story stays coherent), group it into
    aim / method / finding / implication paragraphs, and add a short opener and closer."""
    lo, hi = settings["writing"]["min_words"], settings["writing"]["max_words"]
    sents = [third_person(s) for s in sentences(p.get("abstract", ""))]
    kind = {"review": "review", "article": "study"}.get(p.get("type"), "paper")
    venue = p.get("journal") or "a peer-reviewed journal"
    who = authors_line(p.get("authors", []))
    if p.get("source") == "older":
        opener = (f"From the archive: this {kind} by {who} in {venue} ({p.get('year')}) has been cited "
                  f"{p.get('cited_by', 0):,} times, and its message still matters.")
    else:
        opener = f"Just out in {venue} ({p.get('year')}): a new {kind} by {who}."

    # Roles only move forward, so a stray word never sends a sentence back to an earlier paragraph.
    # The first sentence always opens the "what the paper asks" paragraph.
    paras, current = [], 0
    for i, s in enumerate(sents):
        r = role(s)
        idx = 0 if i == 0 else (ORDER.index(r) if r in ORDER else current)
        if not paras or idx > current:
            current = max(idx, current)
            paras.append([current, [s]])
        else:
            paras[-1][1].append(s)

    def assemble(ps):
        blocks = [opener]
        for r_idx, ss in ps:
            lead = LEADS.get(ORDER[r_idx], "") if r_idx and ss else ""
            # Long paragraphs are split in chunks of 3 sentences for easy reading on a phone.
            for j in range(0, len(ss), 3):
                blocks.append((lead if j == 0 else "") + " ".join(ss[j:j + 3]))
        blocks.append("What does this mean for your classroom, school or teacher education programme? "
                      "Read the paper and tell us in the comments how these findings match your experience.")
        return "\n\n".join(blocks)

    text = assemble(paras)
    # Too long: trim the longest paragraph's last sentence, keeping at least one per paragraph.
    while words(text) > hi:
        longest = max(paras, key=lambda x: words(" ".join(x[1])))
        if len(longest[1]) <= 1:
            text = " ".join(text.split(" ")[: hi])
            break
        longest[1].pop()
        text = assemble(paras)
    if words(text) < lo and p.get("keywords"):
        text = text.replace("\n\nWhat does this mean", f"\n\nKey ideas: {', '.join(k.lower() for k in p['keywords'][:5])}.\n\nWhat does this mean")
    return text


def footer(p: dict) -> str:
    cite = f"{', '.join(p.get('authors', [])[:3])}{' et al.' if len(p.get('authors', [])) > 3 else ''} ({p.get('year')}). {p['title']}. {p.get('journal', '')}."
    link = f"https://doi.org/{p['doi']}" if p.get("doi") else p.get("landing_url", "")
    oa = " (open access)" if p.get("is_oa") else ""
    return f"Paper: {cite}\nRead it: {link}{oa}"


# --- optional AI writers ------------------------------------------------------------------

PROMPT = """You write posts for the Facebook page "Educational Research Digest", read by teachers,
teacher educators, school leaders and education researchers. Using ONLY the paper details below,
write a JSON object with keys:
"title": an appealing post title of at most 12 words, accurate to the findings, no clickbait;
"intro": an introduction of {lo} to {hi} words in plain, warm English, in 3 to 5 short paragraphs:
what question the paper asks, how it was studied, what it found, why it matters for practice,
and one question inviting readers to comment. Do not invent numbers, claims or details not in the abstract.
"hashtags": 3 to 5 topical hashtags.
Return only the JSON.

Title: {title}
Authors: {authors}
Journal: {journal} ({year})
Abstract: {abstract}
"""


def _parse_json(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


CLAUDE_PATHS = ["~/.local/bin/claude", "~/.claude/local/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude"]


def claude_exe() -> str | None:
    found = shutil.which("claude")
    if found:
        return found
    for c in CLAUDE_PATHS:
        path = Path(c).expanduser()
        if path.exists():
            return str(path)
    return None


_claude_failed = False  # after one failure in a run, the rest of the run uses the template


def claude_write(prompt: str, w: dict) -> dict | None:
    """Ask Claude through the Claude Code command line, in print mode, from an empty folder
    so it reads no files. Uses the Claude account Claude Code is signed in with: on GitHub, the
    CLAUDE_CODE_OAUTH_TOKEN secret made with `claude setup-token` (your Claude plan's usage)."""
    global _claude_failed
    if _claude_failed:
        return None
    exe = claude_exe()
    if not exe:
        print("Claude Code is not installed; using the template writer.")
        return None
    if os.environ.get("GITHUB_ACTIONS") and not (os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or os.environ.get("ANTHROPIC_API_KEY")):
        print("No CLAUDE_CODE_OAUTH_TOKEN secret; using the template writer.")
        return None
    base = [exe, "-p", prompt, "--output-format", "json", "--max-turns", "1"]
    if w.get("claude_model"):
        base += ["--model", w["claude_model"]]
    # No tools at all: Claude only writes text and cannot read files or run commands,
    # even if a paper's abstract tried to ask it to.
    cmd = base + ["--tools", "", "--strict-mcp-config"]
    with tempfile.TemporaryDirectory() as empty:
        try:
            r = subprocess.run(cmd, cwd=empty, capture_output=True, text=True, timeout=180)
        except subprocess.TimeoutExpired:
            print("Claude took too long; using the template writer for this run.")
            _claude_failed = True
            return None
        if r.returncode != 0 and "unknown option" in (r.stderr or "").lower():  # older Claude Code
            r = subprocess.run(base + ["--disallowedTools", "Bash,Edit,Write,Read,WebFetch,WebSearch,Glob,Grep,Task,NotebookEdit"],
                               cwd=empty, capture_output=True, text=True, timeout=240)
    if r.returncode != 0:
        print(f"Claude did not answer (exit {r.returncode}): {r.stderr.strip()[:200]}")
        _claude_failed = True
        return None
    try:
        data = json.loads(r.stdout)
        if data.get("is_error"):
            print(f"Claude reported an error: {str(data.get('result'))[:200]}")
            _claude_failed = True
            return None
        text = data.get("result", "")
    except json.JSONDecodeError:
        text = r.stdout
    return _parse_json(text)


def gemini_write(prompt: str, w: dict) -> dict | None:
    """Google Gemini API. Tries the configured model, then the fallbacks if a model name is retired."""
    models = [w.get("gemini_model") or "gemini-flash-latest"] + list(w.get("gemini_fallback_models") or [])
    for model in models:
        r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                          headers={"x-goog-api-key": secrets.get("GEMINI_API_KEY")}, timeout=90,
                          json={"contents": [{"parts": [{"text": prompt}]}],
                                "generationConfig": {"temperature": 0.6, "responseMimeType": "application/json"}})
        if r.status_code == 404:
            print(f"Gemini model {model} not found; trying the next one")
            continue
        if r.status_code == 429:
            print("Gemini free-tier limit reached; using the template for now")
            return None
        r.raise_for_status()
        parts = r.json()["candidates"][0]["content"]["parts"]
        return _parse_json("".join(p.get("text", "") for p in parts))
    return None


def ai_write(p: dict, settings: dict) -> dict | None:
    w = settings["writing"]
    prompt = PROMPT.format(lo=w["min_words"], hi=w["max_words"], title=p["title"],
                           authors=", ".join(p.get("authors", [])[:6]), journal=p.get("journal"),
                           year=p.get("year"), abstract=p.get("abstract", ""))
    try:
        if w.get("provider") == "claude":
            out = claude_write(prompt, w)
        elif w.get("provider") == "gemini" and secrets.get("GEMINI_API_KEY"):
            out = gemini_write(prompt, w)
        elif w.get("provider") == "openai_compatible" and os.environ.get("LLM_API_KEY"):
            base = os.environ.get("LLM_BASE_URL", "").rstrip("/")
            r = requests.post(f"{base}/chat/completions", timeout=90,
                              headers={"Authorization": f"Bearer {os.environ['LLM_API_KEY']}"},
                              json={"model": os.environ.get("LLM_MODEL"), "temperature": 0.6,
                                    "messages": [{"role": "user", "content": prompt}]})
            r.raise_for_status()
            out = _parse_json(r.json()["choices"][0]["message"]["content"])
        else:
            return None
    except Exception as e:  # any failure -> template
        print(f"AI writer failed for {p['doi']}: {e}")
        return None
    if not out or not out.get("intro") or not (w["min_words"] * 0.8 <= words(out["intro"]) <= w["max_words"] * 1.15):
        return None
    return out


def write_post(p: dict, settings: dict) -> dict:
    ai = ai_write(p, settings)
    tags = make_hashtags(p, settings)
    if ai:
        extra = [t if t.startswith("#") else camel(t) for t in ai.get("hashtags", [])]
        merged = tags[:2] + [t for t in extra if t.lower() not in [x.lower() for x in tags[:2]]][:4]
        return {"title": ai["title"].strip(), "intro": ai["intro"].strip(), "hashtags": merged,
                "footer": footer(p), "writer": settings["writing"]["provider"]}
    return {"title": make_title(p), "intro": template_intro(p, settings), "hashtags": tags,
            "footer": footer(p), "writer": "template"}


def full_text(post: dict) -> str:
    """The exact text to paste into Facebook."""
    return f"{post['title']}\n\n{post['intro']}\n\n{post['footer']}\n\n{' '.join(post['hashtags'])}"
