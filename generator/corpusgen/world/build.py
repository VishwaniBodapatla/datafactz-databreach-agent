"""build.py — makes the whole cast: every person card and every staff card.

Usage:
    from corpusgen.config import load_config
    from corpusgen.world.build import build_world
    people, staff = build_world(load_config("corpus.yaml"))

Design choice: every person gets their OWN dice ("person:P0042"), not one
shared "world" dice. So changing how person 42 is made never changes
persons 43..159 — the same idea as one-dice-per-document.
"""

from corpusgen.config import Config
from corpusgen.models import Address, Alias, AliasVariant, Person, Role
from corpusgen.seeding import rng_for
from corpusgen.world import generators as gen
from corpusgen.world import names

# The order we roll attribute dice in. Fixed list (not dict order) so it never changes.
ATTRIBUTE_ORDER = [
    "dob", "ssn", "drivers_license", "passport", "financial_account",
    "payment_card", "medical", "credentials", "address", "phone", "email",
    "health_insurance_id",
]


def _pick_unique_name(rng, taken: set[str]) -> tuple[str, str]:
    """Roll names until we get a full name nobody has yet.

    Shared names must only exist when scenarios.py creates them ON PURPOSE,
    otherwise the answer key would contain a tricky case nobody planned.
    """
    for _ in range(1000):
        first, last = gen.make_name(rng)
        if f"{first} {last}" not in taken:
            taken.add(f"{first} {last}")
            return first, last
    raise RuntimeError("ran out of unique names — add more names to names.py")


def build_person(config: Config, index: int, taken: set[str]) -> Person:
    """Make ONE affected individual with their own private dice."""
    person_id = f"P{index:04d}"
    rng = rng_for(config.seed, f"person:{person_id}")
    rates = config.world.attribute_rates

    first, last = _pick_unique_name(rng, taken)

    # Roll "does this person have X?" for every attribute, in a fixed order.
    # We roll even when the answer is no, so each roll always uses the same dice.
    has = {attr: rng.random() < rates.get(attr, 0.0) for attr in ATTRIBUTE_ORDER}

    address = Address(**gen.make_address(rng)) if has["address"] else None
    # A license is issued by a state: use the home state if we know it.
    license_state = address.state if address else rng.choice(names.CITIES)[1]

    return Person(
        person_id=person_id,
        role=Role.INDIVIDUAL,
        first=first,
        last=last,
        middle_initial=gen.make_middle_initial(rng),
        aliases=[Alias(text=f"{first} {last}", variant=AliasVariant.CANONICAL)],
        dob=gen.make_dob(rng) if has["dob"] else None,
        ssn=gen.make_ssn(rng) if has["ssn"] else None,
        drivers_license=gen.make_drivers_license(rng, license_state) if has["drivers_license"] else None,
        passport=gen.make_passport(rng) if has["passport"] else None,
        financial_account=gen.make_financial_account(rng) if has["financial_account"] else None,
        payment_card=gen.make_payment_card(rng) if has["payment_card"] else None,
        medical=gen.make_medical(rng) if has["medical"] else None,
        credentials=gen.make_credentials(rng, first, last) if has["credentials"] else None,
        address=address,
        phone=gen.make_phone(rng) if has["phone"] else None,
        email=gen.make_email(rng, first, last) if has["email"] else None,
        health_insurance_id=gen.make_health_insurance_id(rng) if has["health_insurance_id"] else None,
    )


def build_staff(config: Config, index: int, taken: set[str]) -> Person:
    """Make ONE employee of the breached company.
    Staff only carry work contact details — they appear in signatures and email headers."""
    person_id = f"S{index:03d}"
    rng = rng_for(config.seed, f"staff:{person_id}")
    first, last = _pick_unique_name(rng, taken)
    return Person(
        person_id=person_id,
        role=Role.STAFF,
        first=first,
        last=last,
        aliases=[Alias(text=f"{first} {last}", variant=AliasVariant.CANONICAL)],
        job_title=names.STAFF_JOB_TITLES[index % len(names.STAFF_JOB_TITLES)],
        phone=gen.make_phone(rng),
        email=gen.make_work_email(first, last),
    )


def build_world(config: Config) -> tuple[list[Person], list[Person]]:
    """Make all individuals and all staff. Returns (people, staff)."""
    taken: set[str] = set()      # full names already used, shared by both groups
    people = [build_person(config, i, taken) for i in range(config.world.people)]
    staff = [build_staff(config, i, taken) for i in range(config.world.staff)]
    return people, staff




# 1. make_ssn: SSNs aren't tracked the way names are, but there are about 890 million possible values for about 127 SSNs, so a clash is roughly a 1-in-100,000 chance. Seed 42 has no duplicates, which I checked.
# 2. make_phone: this is the weak spot. There are only about 79,000 possible numbers, so with about 150 phones a new seed has roughly a 13% chance that two people share one. That could mislead entity resolution. The comment includes how to fix it.
# 3. make_email: two people with the same first initial and last name can get the same address (Robert and Rachel Smith can both become rsmith@example.com). This also affects shared-name pairs: 
# the second person gets a new email built from the same name, so about 1 pair in 16 could end up with identical emails. Seed 42 has no duplicate emails, which I also checked.