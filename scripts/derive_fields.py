#!/usr/bin/env python3
"""Work out a posting's hiring cycle and structured pay from its free-text fields.

Standard library only, no AI. `term` and `pay` stay as the readable text; these
functions turn the clear cases into the structured `cycle` and `payDetail`
fields and leave the unclear ones alone for a person or the routine to set.

  python3 scripts/derive_fields.py            # report what could be filled in; write nothing
  python3 scripts/derive_fields.py --write    # add cycle and payDetail where they are missing and clear

--write only ever adds a missing field. It never changes one that is already
there, and it adds each as a single line, leaving the rest of the file as it was.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_feed import Board  # noqa: E402

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
SEASONS = ("Winter", "Spring", "Summer", "Fall")
OPEN_ENDED = ("Full-time", "Rolling")
CYCLE_RE = re.compile(r"^(?:(?:Winter|Spring|Summer|Fall) \d{4}|Full-time|Rolling)$")
MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10,
          "nov": 11, "dec": 12}
# The season a job belongs to by the month it starts: January to April is the spring
# term, May to July the summer, August to October the fall, November and December winter.
SEASON_OF_MONTH = {1: "Spring", 2: "Spring", 3: "Spring", 4: "Spring", 5: "Summer", 6: "Summer", 7: "Summer",
                   8: "Fall", 9: "Fall", 10: "Fall", 11: "Winter", 12: "Winter"}
PERIODS = ("hour", "week", "month", "year", "total")
CURRENCIES = ("USD", "CAD", "EUR", "GBP")


def valid_cycle(value):
    return isinstance(value, str) and bool(CYCLE_RE.match(value))


def parse_cycle(term, level=""):
    """'Summer 2027', 'Full-time', 'Rolling', or '' when the term doesn't say clearly.

    A named season wins ("Summer 2027 (May-Aug)"). Otherwise the first month
    named decides ("Six months from March 2027" is Spring 2027). Two seasons
    ("Winter/Spring 2027"), a bare year or a bare length give ''.
    """
    text = " ".join(str(term or "").split())
    low = text.lower()
    if not text:
        return "Full-time" if level == "Entry-level" else ""
    if re.search(r"\b(rolling|year-round|flexible start)\b", low):
        return "Rolling"
    year = re.search(r"\b(20\d{2})\b", text)
    seasons = [s for s in SEASONS if re.search(rf"\b{s.lower()}\b", low)] + (["Fall"] if re.search(r"\bautumn\b", low) else [])
    if len(set(seasons)) > 1:
        return ""
    if seasons:
        return f"{seasons[0]} {year.group(1)}" if year else ""
    month = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", low)
    if month and year and not re.search(r"\bor\b", low):
        return f"{SEASON_OF_MONTH[MONTHS[month.group(1)]]} {year.group(1)}"
    if not month and re.search(r"\bfull-time\b", low) and not re.search(r"\b(weeks?|months?|contract|part-time|temp)\b", low):
        return "Full-time"
    return ""


AMOUNT = r"(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?"
PAY_RE = re.compile(
    r"(?P<cur>CA\$|CAD ?\$?|USD ?\$?|\$|€|£)\s?(?P<low>" + AMOUNT + r")\s?(?P<lowk>[kK])?"
    r"(?:\s?(?:–|-|to)\s?(?:CA\$|\$|€|£)?\s?(?P<high>" + AMOUNT + r")\s?(?P<highk>[kK])?)?")
PERIOD_RES = (("hour", r"/\s?h(?:ou)?r\b|per hour|an hour|\bhourly\b"),
              ("week", r"/\s?w(?:ee)?k\b|per week|a week"),
              ("month", r"/\s?mo(?:nth)?\b|per month|a month|\bmonthly\b"),
              ("year", r"/\s?y(?:ea)?r\b|per year|a year|\bannual"),
              ("total", r"\bstipend\b|for the summer|\btotal\b"))


def _number(text, k):
    return float(text.replace(",", "")) * (1000 if k else 1)


def parse_pay(pay):
    """{'low', 'high', 'period', 'currency'} for a clear pay statement, else None.

    Returns None when no amount is given, the unit can't be told, or the text
    gives more than one rate (for example one for interns and one for full-time),
    which needs a person to choose.
    """
    text = " ".join(str(pay or "").split())
    matches = list(PAY_RE.finditer(text))
    if not matches or re.search(r"unit not stated|currency not stated", text.lower()):
        return None
    m = matches[0]
    cur = m.group("cur").upper().replace(" ", "")
    currency = {"$": "USD", "USD": "USD", "USD$": "USD", "CA$": "CAD", "CAD": "CAD", "CAD$": "CAD", "€": "EUR", "£": "GBP"}[cur]
    low = _number(m.group("low"), m.group("lowk"))
    high = _number(m.group("high"), m.group("highk")) if m.group("high") else low
    if m.group("highk") and not m.group("lowk") and low < 1000:
        low *= 1000                                   # "$60–68K"
    if high < low:
        return None
    rest = text[m.end():].lower()
    found = [(re.search(rx, rest).start(), name) for name, rx in PERIOD_RES if re.search(rx, rest)]
    period = min(found)[1] if found else ("year" if low >= 10000 else None)
    if period is None:
        return None
    # A second amount with its own unit means two different rates: leave it to a person.
    later = [x for x in matches[1:] if x.start() > m.end() + (min(found)[0] if found else 0)]
    if any(any(re.search(rx, text[x.end():x.end() + 14].lower()) for _, rx in PERIOD_RES[:4]) for x in later):
        return None
    if re.search(r"\b(?:or|;)\s*(?:CA\$|\$|€|£)\s?\d", text) and len(matches) > 1 and "about" not in text.lower():
        return None
    clean = lambda v: int(v) if float(v).is_integer() else round(v, 2)  # noqa: E731
    return {"low": clean(low), "high": clean(high), "period": period, "currency": currency}


def valid_pay_detail(value):
    return (isinstance(value, dict) and set(value) == {"low", "high", "period", "currency"}
            and all(isinstance(value[k], (int, float)) and not isinstance(value[k], bool) and value[k] > 0 for k in ("low", "high"))
            and value["low"] <= value["high"] and value["period"] in PERIODS and value["currency"] in CURRENCIES)


# --------------------------------------------------------------------------
# One-off fill
# --------------------------------------------------------------------------

def insert_after(raw, key, line):
    """Add one top-level line after the line that sets `key`, without touching anything else."""
    m = re.search(rf'^  "{re.escape(key)}": .*\n', raw, re.M)
    return raw[:m.end()] + line + "\n" + raw[m.end():] if m else None


def proposals(root: Path):
    """[(path, raw text, posting, cycle or None, payDetail or None)] for postings missing either field."""
    board = Board(root)
    base = root / board.paths["postings"]
    out = []
    for p in sorted(base.rglob("*.json")):
        if board.paths["errors"] in p.relative_to(base).parts:
            continue
        try:
            raw = p.read_text(encoding="utf-8")
            d = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            continue
        if not isinstance(d, dict) or d.get("status") not in ("open", "closed", "pending"):
            continue
        cycle = parse_cycle(d.get("term"), d.get("level")) if "cycle" not in d else None
        pay = parse_pay(d.get("pay")) if "payDetail" not in d else None
        out.append((p, raw, d, cycle or None, pay))
    return out


def write(root: Path):
    done = {"cycle": 0, "payDetail": 0}
    for p, raw, d, cycle, pay in proposals(root):
        new = raw
        if pay:
            line = '  "payDetail": ' + json.dumps(pay, ensure_ascii=False) + ","
            new = insert_after(new, "pay", line) or new
        if cycle:
            new = insert_after(new, "term", f'  "cycle": {json.dumps(cycle)},') or new
        if new == raw:
            continue
        after = json.loads(new)
        expect = dict(d, **({"cycle": cycle} if "cycle" in after else {}), **({"payDetail": pay} if "payDetail" in after else {}))
        if after != expect:
            raise ValueError(f"{p}: adding the fields would change something else; nothing written for this file")
        p.write_text(new, encoding="utf-8")
        done["cycle"] += "cycle" in after and "cycle" not in d
        done["payDetail"] += "payDetail" in after and "payDetail" not in d
    return done


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true", help="add the fields to posting files where they are missing and clear")
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root)
    if a.write:
        done = write(root)
        print(f"# added cycle to {done['cycle']} postings and payDetail to {done['payDetail']}")
        return 0
    rows = proposals(root)
    no_cycle = [d for _, _, d, c, _ in rows if "cycle" not in d]
    no_pay = [d for _, _, d, _, _ in rows if "payDetail" not in d]
    print(f"# cycle: {sum(1 for _, _, d, c, _ in rows if c)} of {len(no_cycle)} postings without one can be filled in")
    print(f"# payDetail: {sum(1 for _, _, d, _, p in rows if p)} of {len(no_pay)} postings without one can be filled in "
          f"({sum(1 for d in no_pay if not str(d.get('pay') or '').strip())} state no pay)")
    for _, _, d, c, _ in rows:
        if "cycle" not in d and not c and str(d.get("term") or "").strip():
            print(f"CYCLE?\t{d['id']}\t{d.get('level', '')}\t{d.get('term')}")
    for _, _, d, _, pay in rows:
        if "payDetail" not in d and not pay and re.search(r"\d", str(d.get("pay") or "")):
            print(f"PAY?\t{d['id']}\t{d.get('pay')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
