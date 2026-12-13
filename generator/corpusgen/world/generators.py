"""generators.py — recipes for ONE fake value each.

Every function:
  * takes `rng` (a private dice set from seeding.py) as its first argument,
  * never uses the global `random` module,
  * returns one value in its CLEAN (canonical) form.

How the value LOOKS in a document ("123 45 6789") is decided later, in
plan/formats.py. Here we only make the true value.

Safety: every value is built to be fake by construction where a reserved
range exists (phones, emails, card test prefix). See notes on SSNs.
"""

import random
from datetime import date

from corpusgen.world import names


# ---- Names --------------------------------------------------------------------

def make_name(rng: random.Random) -> tuple[str, str]:
    """A (first, last) pair, e.g. ("Robert", "Smith")."""
    return rng.choice(names.FIRST_NAMES), rng.choice(names.LAST_NAMES)


def make_middle_initial(rng: random.Random) -> str | None:
    """About 60% of people have a middle initial on file."""
    if rng.random() < 0.6:
        return rng.choice("ABCDEFGHJKLMNPRSTW")
    return None


# ---- Dates ----------------------------------------------------------------------

def make_dob(rng: random.Random) -> date:
    """Date of birth for an adult: born 1945-2004.
    Day capped at 28 so every month is valid without extra logic."""
    return date(rng.randint(1945, 2004), rng.randint(1, 12), rng.randint(1, 28))


# ---- Government IDs -------------------------------------------------------------

# Never issued by the SSA: area 000, 666, 900-999; group 00; serial 0000.
INVALID_SSN_AREAS = {0, 666} | set(range(900, 1000))


def make_ssn(rng: random.Random) -> str:
    """A structurally VALID SSN: '123-45-6789'.

    Note for the design doc: a random valid-structure SSN could, by pure chance,
    equal a real person's number. It is never linked to any real identity, but
    confirm this choice with your mentor. (The invalid ranges are used for traps.)

    Uniqueness: SSNs are NOT tracked. Unlike names (see _pick_unique_name in
    build.py) there is no "taken" set, so two people could in theory get the
    same SSN. In practice the risk is tiny: there are ~890 million possible
    values (897 areas x 99 groups x 9,999 serials) and the full corpus makes
    ~127, so the chance of any clash is about 1 in 100,000. Checked for seed 42:
    no duplicate SSNs in corpus.yaml or corpus.dev.yaml. If you ever need a
    guarantee, keep a set of used SSNs and re-roll on a clash, as names do.
    """
    area = rng.choice([a for a in range(1, 900) if a not in INVALID_SSN_AREAS])
    group = rng.randint(1, 99)
    serial = rng.randint(1, 9999)
    return f"{area:03d}-{group:02d}-{serial:04d}"


def make_invalid_ssn(rng: random.Random) -> str:
    """An SSN-shaped number that can NEVER be real (used as a trap)."""
    area = rng.choice([0, 666, rng.randint(900, 999)])
    return f"{area:03d}-{rng.randint(1, 99):02d}-{rng.randint(1, 9999):04d}"


def make_drivers_license(rng: random.Random, state: str) -> str:
    """'OH-T4821937': state code + one letter + 7 digits (simplified format)."""
    letter = rng.choice("ABCDEFGHJKLMNPRSTWXY")
    digits = "".join(str(rng.randint(0, 9)) for _ in range(7))
    return f"{state}-{letter}{digits}"


def make_passport(rng: random.Random) -> str:
    """9 digits, first digit never 0: '583920174'."""
    return str(rng.randint(1, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(8))


# ---- Money --------------------------------------------------------------------

def luhn_check_digit(partial: str) -> str:
    """The last digit that makes a card number pass the Luhn checksum.

    Luhn: starting from the right, double every second digit
    (subtract 9 if it goes over 9), add everything up; the total must end in 0.
    """
    total = 0
    for i, ch in enumerate(reversed(partial)):
        n = int(ch)
        if i % 2 == 0:          # these positions get doubled once the check digit is appended
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return str((10 - total % 10) % 10)


def is_luhn_valid(number: str) -> bool:
    """True if a full card number passes Luhn. Used by tests and by traps."""
    digits = number.replace(" ", "").replace("-", "")
    return digits.isdigit() and luhn_check_digit(digits[:-1]) == digits[-1]


def make_payment_card(rng: random.Random) -> str:
    """16-digit card that PASSES Luhn: '4111110482930019'.
    Starts with 411111, a well-known test prefix used by payment sandboxes."""
    partial = "411111" + "".join(str(rng.randint(0, 9)) for _ in range(9))
    return partial + luhn_check_digit(partial)


def make_luhn_failing_number(rng: random.Random) -> str:
    """Card-shaped 16 digits that FAIL Luhn (a trap: not a real card)."""
    card = make_payment_card(rng)
    wrong = str((int(card[-1]) + rng.randint(1, 9)) % 10)
    return card[:-1] + wrong


def make_financial_account(rng: random.Random) -> str:
    """'Fifth Harbor Bank 004417829301': invented bank + 10-12 digit account.
    No routing numbers: those identify REAL banks."""
    length = rng.randint(10, 12)
    account = "".join(str(rng.randint(0, 9)) for _ in range(length))
    return f"{rng.choice(names.BANKS)} {account}"


# ---- Health ---------------------------------------------------------------------

def make_medical(rng: random.Random) -> str:
    """'Type 2 diabetes (MRN 448120)': a condition + medical record number."""
    mrn = rng.randint(100000, 999999)
    return f"{rng.choice(names.MEDICAL_CONDITIONS)} (MRN {mrn})"


def make_health_insurance_id(rng: random.Random) -> str:
    """'NWM48291736': plan prefix + 8 digits. Letters in front so it can never
    look like an SSN or a phone number."""
    return "NWM" + "".join(str(rng.randint(0, 9)) for _ in range(8))


# ---- Logins ---------------------------------------------------------------------

def make_credentials(rng: random.Random, first: str, last: str) -> str:
    """'rsmith81 / Maple!2291': username + password, as they'd leak in a ticket."""
    username = f"{first[0].lower()}{last.lower()}{rng.randint(10, 99)}"
    password = f"{rng.choice(names.PASSWORD_WORDS)}{rng.choice('!@#$%')}{rng.randint(1000, 9999)}"
    return f"{username} / {password}"


# ---- Contact --------------------------------------------------------------------

def make_address(rng: random.Random) -> dict:
    """A home address as a dict (models.Address is built from it in build.py)."""
    city, state, zip3 = rng.choice(names.CITIES)
    street = f"{rng.randint(10, 9899)} {rng.choice(names.STREET_NAMES)} {rng.choice(names.STREET_TYPES)}"
    if rng.random() < 0.15:
        street += f", Apt {rng.randint(1, 40)}"
    return {"street": street, "city": city, "state": state, "zip": f"{zip3}{rng.randint(0, 99):02d}"}


def make_phone(rng: random.Random) -> str:
    """'(412) 555-0123'. 555-0100..555-0199 is reserved for fiction: never a real line.

    Uniqueness: phones are NOT tracked, and this is the weakest spot. Only the
    area code (~790 options) and the last two digits (00-99) vary, so there are
    only ~79,000 possible numbers. With ~150 phones in the full corpus, any given
    seed has roughly a 13% chance that two people share one. Seed 42 has none
    (checked), but a new seed might. A shared phone looks like evidence that two
    records are the same person, so a clash would mislead entity resolution.
    Fix if needed: track used phones in build_world() and re-roll on a clash.
    """
    area = rng.randint(201, 989)
    return f"({area}) 555-01{rng.randint(0, 99):02d}"


def make_email(rng: random.Random, first: str, last: str) -> str:
    """'rsmith@example.com'. Only reserved example domains: never a real mailbox.

    Uniqueness: emails are NOT tracked. Three of the four styles have no number,
    so different people can collide: "Robert Smith" and "Rachel Smith" can both
    become rsmith@example.com (same first initial + same last name + same domain).
    This also matters for shared-name pairs: scenarios.py gives person B a NEW
    email built from the SAME name as person A, so about 1 pair in 16 could end
    up with an identical email, which would wrongly suggest they are one person.
    Seed 42 has no duplicate emails (checked). Fix if needed: track used emails
    and re-roll on a clash (e.g. force the numbered style).
    """
    style = rng.randint(0, 3)
    f, l = first.lower(), last.lower()
    local = [f"{f[0]}{l}", f"{f}.{l}", f"{f}{l}{rng.randint(1, 99)}", f"{l}.{f[0]}"][style]
    return f"{local}@{rng.choice(names.PERSONAL_EMAIL_DOMAINS)}"


def make_work_email(first: str, last: str) -> str:
    """Staff email at the fictional breached company: 'r.smith@northwind-meridian.example'."""
    return f"{first[0].lower()}.{last.lower()}@{names.COMPANY_DOMAIN}"
