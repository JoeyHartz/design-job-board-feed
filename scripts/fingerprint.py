#!/usr/bin/env python3
"""Job-description fingerprints, to flag possible agency reposts (WP7).

Standard library only. A Python port of career-ops `fingerprint-core.mjs`
(MIT, commit dab4bd1; see NOTICE.md): a 64-bit SimHash over 3-word shingles of
the normalized description. Near-identical descriptions land within a few bits
of each other, so two jobs can be compared later from their 16-hex-character
fingerprints alone. The description itself is never stored (guardrail G6):
only the hash is.

A match is a flag for the routine, never a filter: nothing is dropped because
of it.

This module has no command of its own; collect_candidates.py uses it.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
import unicodedata

# Descriptions shorter than this (after normalization) carry too little signal.
MIN_TEXT = 200
# Similarity at or above this is reported: 0.92 is at most 5 of 64 bits apart.
THRESHOLD = 0.92
# Only compare with fingerprints seen this recently.
WINDOW_DAYS = 90

FINGERPRINT_RE = re.compile(r"^[0-9a-f]{16}$")
_TAG = re.compile(r"<[^>]*(>?)")
_ENTITY = re.compile(r"&[a-z#0-9]+;", re.IGNORECASE)
_URL = re.compile(r"https?://\S+")


def _keep_only(text, categories, sep):
    """Each run of characters whose Unicode category doesn't start with one of
    `categories` becomes `sep` (the \\p{...} classes of the JavaScript original)."""
    out, gap = [], False
    for ch in text:
        if unicodedata.category(ch)[0] in categories:
            if gap and out:
                out.append(sep)
            out.append(ch)
            gap = False
        else:
            gap = True
    if gap and sep and out:
        out.append(sep)
    return "".join(out)


def normalize(text):
    """Lowercase words and numbers, one space apart: tags, entities and links removed."""
    s = str(text or "").lower()
    s = _TAG.sub(lambda m: " " if m.group(1) else m.group(0), s)
    s = _ENTITY.sub(" ", s)
    s = _URL.sub(" ", s)
    return _keep_only(s, "LN", " ").strip()


def fingerprint(text):
    """64-bit SimHash of a description as 16 lowercase hex characters, or "" when
    the text is too short to tell real matches from boilerplate."""
    norm = normalize(text)
    if len(norm) < MIN_TEXT:
        return ""
    tokens = norm.split(" ")
    if len(tokens) < 3:
        return ""
    weights = [0] * 64
    for i in range(len(tokens) - 2):
        shingle = f"{tokens[i]} {tokens[i + 1]} {tokens[i + 2]}"
        h = int.from_bytes(hashlib.sha1(shingle.encode("utf-8")).digest()[:8], "big")
        for bit in range(64):            # bit 0 is the most significant bit
            weights[bit] += 1 if (h >> (63 - bit)) & 1 else -1
    value = 0
    for bit in range(64):
        if weights[bit] > 0:
            value |= 1 << (63 - bit)
    return f"{value:016x}"


def similarity(a, b):
    """1 - (bits that differ) / 64; 0 when either fingerprint is empty or malformed."""
    if not FINGERPRINT_RE.match(a or "") or not FINGERPRINT_RE.match(b or ""):
        return 0.0
    return 1 - bin(int(a, 16) ^ int(b, 16)).count("1") / 64


def company_key(name):
    """Key for "a different employer": letters, marks and digits of any script, NFKC, lowercase."""
    s = unicodedata.normalize("NFKC", str(name or "")).lower().replace("̇", "")
    return _keep_only(s, "LMN", "")


def cross_listings(offers, history, today: dt.date, threshold=THRESHOLD, window_days=WINDOW_DAYS):
    """Offers whose fingerprint nearly matches a recent history row from a DIFFERENT
    employer (same-employer matches are ordinary reposts, not agency ones).

    offers:  [{"url", "company", "fingerprint"}]
    history: [{"url", "company", "fingerprint", "date": "YYYY-MM-DD"}, ...]
    Returns [(offer, row, score)], best first."""
    cutoff = (today - dt.timedelta(days=window_days)).isoformat()
    recent = [(r, company_key(r.get("company"))) for r in history
              if FINGERPRINT_RE.match(r.get("fingerprint") or "") and str(r.get("date") or "") >= cutoff]
    found = []
    for offer in offers:
        fp = offer.get("fingerprint") or ""
        if not FINGERPRINT_RE.match(fp):
            continue
        key = company_key(offer.get("company"))
        for row, row_key in recent:
            if row_key == key or row.get("url") == offer.get("url"):
                continue
            score = similarity(fp, row["fingerprint"])
            if score >= threshold:
                found.append((offer, row, score))
    found.sort(key=lambda m: -m[2])
    return found
