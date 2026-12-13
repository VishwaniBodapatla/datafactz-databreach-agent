"""names.py — helpers to make names and dates comparable. No database access.

Used by entity resolution to decide whether two mentions could be the same person:
    clean_name        '> - Barbara Tanaka 8375'  -> 'Barbara Tanaka'   ('Bill', addresses, emails -> '')
    split_name        'Smith, Robert J.'         -> ('robert', 'smith', ['robert', 'j'])
    normalize_dob     '04/09/1997'               -> '1997-04-09'
    names_compatible  'Bob Smith' vs 'Robert Smith' -> 'nickname'
"""

import re
from datetime import datetime
from difflib import SequenceMatcher


# ── 1. Dates of birth: one format for all ────────────────────────────────────
DOB_FORMATS = ["%m/%d/%Y", "%Y-%m-%d", "%d-%b-%Y", "%d-%B-%Y", "%B %d, %Y", "%B %d %Y", "%b %d, %Y", "%b %d %Y"]


def normalize_dob(text):
    """'04/09/1997', '1997-04-09', '09-Apr-1997', 'April 9, 1997' -> '1997-04-09' (US order: month first).
    Returns the text unchanged if no format matches."""
    cleaned = " ".join(text.replace(",", ", ").split()).replace(" ,", ",")
    for fmt in DOB_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return text


# ── 2. Cleaning and splitting names ──────────────────────────────────────────
STREET_WORDS = re.compile(r"\b(street|st|road|rd|avenue|ave|way|drive|lane|ln|place|pl|boulevard|blvd|court|ct|"
                          r"circle|terrace|parkway|suite|apt)\b", re.IGNORECASE)


def clean_name(name):
    """Tidy a name, or return '' when it is not a usable person name.
    '> - Barbara Tanaka 8375' -> 'Barbara Tanaka'      'Dr. Elaine Marsh' -> 'Elaine Marsh'
    Rejected (''): email addresses, single words ('Bill', 'Lee'), street addresses ('Harbor Court Omaha, NE')."""
    if "@" in name:
        return ""
    name = re.sub(r"[^A-Za-z.,'\- ]", " ", name)
    name = re.sub(r"^\s*(dr|mr|mrs|ms|miss|prof)\.?\s+", "", name, flags=re.IGNORECASE)   # titles
    name = " ".join(name.split()).strip(" -,")
    words = [w for w in re.split(r"[\s,]+", name) if w.strip(".")]
    if len(words) < 2 or STREET_WORDS.search(name):
        return ""
    return name


def split_name(name):
    """Returns (first, last, all_but_last), lowercase.
    'Smith, Robert J.' -> ('robert', 'smith', ['robert', 'j'])   (comma = 'Last, First')
    'A. B. Keane'      -> ('a', 'keane', ['a', 'b'])"""
    name = name.strip()
    if "," in name:
        last, first = [p.strip() for p in name.split(",", 1)]
        name = f"{first} {last}"
    parts = [p.strip(".").lower() for p in re.split(r"[\s.]+", name) if p.strip(".")]
    if not parts:
        return "", "", []
    return parts[0], parts[-1], parts[:-1]


# ── 3. Could two names be the same person? ───────────────────────────────────
# Common English nicknames, so "Bob Smith" can match "Robert Smith".
NICKNAMES = {
    "robert": ["bob", "rob", "bobby", "robbie"], "william": ["bill", "will", "billy", "liam"],
    "james": ["jim", "jimmy", "jamie"], "john": ["jack", "johnny"], "michael": ["mike", "mikey"],
    "david": ["dave", "davey"], "richard": ["rick", "dick", "rich", "richie"], "thomas": ["tom", "tommy"],
    "charles": ["chuck", "charlie"], "joseph": ["joe", "joey"], "daniel": ["dan", "danny"],
    "matthew": ["matt"], "anthony": ["tony"], "andrew": ["andy", "drew"], "christopher": ["chris"],
    "joshua": ["josh"], "steven": ["steve"], "stephen": ["steve"], "edward": ["ed", "eddie", "ted"],
    "benjamin": ["ben", "benny"], "samuel": ["sam", "sammy"], "nicholas": ["nick", "nicky"],
    "alexander": ["alex", "xander"], "jonathan": ["jon", "johnny"], "timothy": ["tim", "timmy"],
    "patrick": ["pat"], "gregory": ["greg"], "raymond": ["ray"], "kenneth": ["ken", "kenny"],
    "ronald": ["ron", "ronnie"], "gerald": ["gerry", "jerry"], "lawrence": ["larry"], "frederick": ["fred", "freddie"],
    "elizabeth": ["liz", "beth", "betty", "lizzie", "eliza"], "katherine": ["kate", "kathy", "katie", "kat"],
    "catherine": ["cathy", "kate", "katie"], "margaret": ["maggie", "meg", "peggy"], "jennifer": ["jen", "jenny"],
    "patricia": ["pat", "patty", "trish"], "susan": ["sue", "susie"], "rebecca": ["becky", "becca"],
    "jessica": ["jess", "jessie"], "deborah": ["deb", "debbie"], "victoria": ["vicky", "tori"],
    "abigail": ["abby"], "christina": ["chris", "tina"], "alexandra": ["alex", "lexi", "sandra"],
    "samantha": ["sam", "sammy"], "stephanie": ["steph"], "kimberly": ["kim"], "melissa": ["mel", "missy"],
    "pamela": ["pam"], "barbara": ["barb", "babs"], "theresa": ["terry", "tess"], "cynthia": ["cindy"],
    "jacqueline": ["jackie"], "allison": ["ally", "allie"], "natalie": ["nat"], "olivia": ["liv", "livvy"],
    "sophia": ["sophie"], "hannah": ["anna"],
}
NICK_TO_FULL = {}
for full, nicks in NICKNAMES.items():
    for n in nicks:
        NICK_TO_FULL.setdefault(n, set()).add(full)


def similar(a, b, threshold=0.8):
    """True when two words are at least 80% alike (catches typos: 'taylor' / 'tyalor')."""
    return SequenceMatcher(None, a, b).ratio() >= threshold


def first_names_match(a, b):
    """Could these first names be the same person? Returns the reason, or None."""
    if a == b:
        return "same first name"
    if len(a) == 1 or len(b) == 1:
        return "initial" if a[0] == b[0] else None
    if b in NICKNAMES.get(a, []) or a in NICKNAMES.get(b, []) or (NICK_TO_FULL.get(a, set()) & NICK_TO_FULL.get(b, set())):
        return "nickname"
    if len(a) > 3 and len(b) > 3 and similar(a, b):
        return "typo"
    return None


def names_compatible(name_a, name_b):
    """Could these full names be the same person? Returns a reason or None.
    Last names must be equal or a typo of each other (maiden names need a shared ID, decided elsewhere)."""
    first_a, last_a, _ = split_name(name_a)
    first_b, last_b, _ = split_name(name_b)
    if not last_a or not last_b:
        return None
    if last_a == last_b:
        last_reason = None
    elif len(last_a) > 3 and len(last_b) > 3 and similar(last_a, last_b):
        last_reason = "typo in last name"
    else:
        return None
    first_reason = first_names_match(first_a, first_b)
    if not first_reason:
        return None
    reasons = [r for r in (first_reason, last_reason) if r and r != "same first name"]
    return " + ".join(reasons) or "same name"