"""formats.py — how a value LOOKS in a document.

The person card stores ONE clean value:  ssn = "123-45-6789"
Real documents write it many ways:      "123-45-6789", "123 45 6789", "123456789"

For every value we return TWO things:
    surface     -> exactly what gets written into the file (what verify searches for)
    normalized  -> one standard form, used for scoring (so all spellings count as the same)

Your breach system's job is to turn any surface back into the normalized form.
"""

import random
import re

from pydantic import BaseModel

from corpusgen.models import ElementType, Person

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]


class Shown(BaseModel):
    """One value as it appears in a document, plus its scoring form."""
    surface: str
    normalized: str


def digits(text: str) -> str:
    """Keep only 0-9. '(412) 555-0123' -> '4125550123'."""
    return re.sub(r"\D", "", text)


# ---- One function per element type ---------------------------------------------

def show_ssn(rng: random.Random, ssn: str) -> Shown:
    d = digits(ssn)
    surface = rng.choice([
        ssn,                                   # 123-45-6789
        f"{d[:3]} {d[3:5]} {d[5:]}",           # 123 45 6789
        d,                                     # 123456789
    ])
    return Shown(surface=surface, normalized=ssn)


def show_ssn_last4(rng: random.Random, ssn: str) -> Shown:
    last4 = ssn[-4:]
    surface = rng.choice([
        f"XXX-XX-{last4}",
        f"***-**-{last4}",
        f"ending in {last4}",
        f"last four {last4}",
    ])
    return Shown(surface=surface, normalized=last4)


def show_dob(rng: random.Random, dob) -> Shown:
    surface = rng.choice([
        f"{dob.month:02d}/{dob.day:02d}/{dob.year}",          # 03/03/1981
        f"{MONTHS[dob.month - 1]} {dob.day}, {dob.year}",     # March 3, 1981
        dob.isoformat(),                                      # 1981-03-03
        f"{dob.day:02d}-{MONTHS[dob.month - 1][:3]}-{dob.year}",  # 03-Mar-1981
    ])
    return Shown(surface=surface, normalized=dob.isoformat())


def show_phone(rng: random.Random, phone: str) -> Shown:
    d = digits(phone)
    surface = rng.choice([
        phone,                                 # (412) 555-0123
        f"{d[:3]}-{d[3:6]}-{d[6:]}",           # 412-555-0123
        f"{d[:3]}.{d[3:6]}.{d[6:]}",           # 412.555.0123
        f"+1 {d[:3]} {d[3:6]} {d[6:]}",        # +1 412 555 0123
    ])
    return Shown(surface=surface, normalized=d)


def show_card(rng: random.Random, card: str) -> Shown:
    groups = [card[i:i + 4] for i in range(0, 16, 4)]
    surface = rng.choice([
        card,                                  # 4111110482930019
        " ".join(groups),                      # 4111 1104 8293 0019
        "-".join(groups),                      # 4111-1104-8293-0019
    ])
    return Shown(surface=surface, normalized=card)


def show_card_last4(rng: random.Random, card: str) -> Shown:
    last4 = card[-4:]
    surface = rng.choice([
        f"**** **** **** {last4}",
        f"card ending {last4}",
        f"XXXX-XXXX-XXXX-{last4}",
    ])
    return Shown(surface=surface, normalized=last4)


def show_address(rng: random.Random, p: Person) -> Shown:
    a = p.address
    one_line = a.one_line()
    surface = rng.choice([
        one_line,                                          # 18 Oak Street, Dayton, OH 45402
        f"{a.street}\n{a.city}, {a.state} {a.zip}",        # two lines, like an envelope
        f"{a.street.upper()}, {a.city.upper()} {a.state} {a.zip}",
    ])
    return Shown(surface=surface, normalized=one_line)


def show_account(rng: random.Random, account: str) -> Shown:
    bank, number = account.rsplit(" ", 1)
    surface = rng.choice([
        account,                               # Granite Trust 7153815356
        f"Acct #{number}",                     # Acct #7153815356
        f"{bank}, account {number}",
    ])
    return Shown(surface=surface, normalized=number)


def show_as_is(value: str) -> Shown:
    """For values with one natural form: email, passport, license, medical, credentials."""
    return Shown(surface=value, normalized=value)


def show_name(alias_text: str, person: Person) -> Shown:
    """Names: the surface is whichever alias the planner picked;
    normalized is always the person's real full name."""
    return Shown(surface=alias_text, normalized=person.full_name)


# ---- One entry point for everything ------------------------------------------------

def show(rng: random.Random, element: ElementType, p: Person) -> Shown:
    """Pick a display form for one of this person's values.
    Raises if the person doesn't have that value (the planner must check first)."""
    if element == ElementType.SSN:
        return show_ssn(rng, p.ssn)
    if element == ElementType.SSN_LAST4:
        return show_ssn_last4(rng, p.ssn)
    if element == ElementType.DOB:
        return show_dob(rng, p.dob)
    if element == ElementType.PHONE:
        return show_phone(rng, p.phone)
    if element == ElementType.PAYMENT_CARD:
        return show_card(rng, p.payment_card)
    if element == ElementType.CARD_LAST4:
        return show_card_last4(rng, p.payment_card)
    if element == ElementType.ADDRESS:
        return show_address(rng, p)
    if element == ElementType.FINANCIAL_ACCOUNT:
        return show_account(rng, p.financial_account)
    if element == ElementType.EMAIL:
        return show_as_is(p.email)
    if element == ElementType.PASSPORT:
        return show_as_is(p.passport)
    if element == ElementType.DRIVERS_LICENSE:
        return show_as_is(p.drivers_license)
    if element == ElementType.MEDICAL:
        return show_as_is(p.medical)
    if element == ElementType.CREDENTIALS:
        return show_as_is(p.credentials)
    if element == ElementType.HEALTH_INSURANCE_ID:
        return show_as_is(p.health_insurance_id)
    raise ValueError(f"show() does not handle {element}; use show_name() for names")


def has_value(element: ElementType, p: Person) -> bool:
    """Does this person actually have data for this element?"""
    field = {
        ElementType.SSN_LAST4: "ssn",
        ElementType.CARD_LAST4: "payment_card",
    }.get(element, element.value)
    return getattr(p, field, None) is not None
