"""scenarios.py — Stage 2: plant the tricky cases on the person cards.

Takes the cast from world/build.py and:
  1. creates SHARED-NAME pairs   (two different people, same full name)
  2. gives NAME VARIANTS         (Bob Smith, R. Smith, Smith Robert, typos, maiden names)
  3. picks PARTIAL-ID CHAINS     (full SSN in one doc, "SSN ending 6789" in another)
  4. picks the ROSTER            (80 people in one spreadsheet)
and writes every case into the edge-case register with the CORRECT answer.

Each scenario type uses its own dice ("scenarios:shared", "scenarios:variants"...),
so changing one never reshuffles the others.

The planner (Stage 3) reads the result to decide which documents show what.
"""

from pydantic import BaseModel

from corpusgen.config import Config
from corpusgen.models import Alias, AliasVariant, EdgeCase, EdgeCaseKind, Person
from corpusgen.seeding import rng_for
from corpusgen.world import generators as gen
from corpusgen.world import names


# =============================================================================
# The result of Stage 2
# =============================================================================

class SharedPair(BaseModel):
    a: str                 # person_id of the original
    b: str                 # person_id renamed to match a
    ambiguous: bool        # True -> documents won't contain enough to tell them apart


class Scenarios(BaseModel):
    """Everything the planner needs to know about the planted tricky cases."""
    people: list[Person]                 # the cast, now with extra aliases + shared names
    edge_cases: list[EdgeCase]           # the register: case + correct expected outcome
    shared_pairs: list[SharedPair]
    variant_ids: list[str]               # people who appear under several names
    chain_ids: list[str]                 # people in partial-SSN chains
    roster_ids: list[str]                # the 80 people in the big spreadsheet


# =============================================================================
# Name-variant recipes (all derived from the real name, except nickname/maiden)
# =============================================================================

def make_initials(p: Person) -> str:
    """'R. Smith' or, with a middle initial, 'R. J. Smith'."""
    if p.middle_initial:
        return f"{p.first[0]}. {p.middle_initial}. {p.last}"
    return f"{p.first[0]}. {p.last}"


def make_order_swap(rng, p: Person) -> str:
    """'Smith, Robert' or 'SMITH ROBERT' — how databases and forms write names."""
    return rng.choice([f"{p.last}, {p.first}", f"{p.last.upper()} {p.first.upper()}"])


def make_typo(rng, p: Person) -> str:
    """One small realistic mistake in the first OR last name.
    swap two neighbouring letters / drop a letter / double a letter."""
    target = rng.choice(["first", "last"])
    word = p.first if target == "first" else p.last
    i = rng.randint(1, len(word) - 2)          # never touch the first or last letter
    kind = rng.choice(["swap", "drop", "double"])
    if kind == "swap":
        typo = word[:i] + word[i + 1] + word[i] + word[i + 2:]
    elif kind == "drop":
        typo = word[:i] + word[i + 1:]
    else:
        typo = word[:i] + word[i] + word[i:]
    if typo == word:                            # swapping "ll" changes nothing: fall back to drop
        typo = word[:i] + word[i + 1:]
    return f"{typo} {p.last}" if target == "first" else f"{p.first} {typo}"


def make_nickname(rng, p: Person) -> str | None:
    """'Bob Smith' — only if the first name has known nicknames."""
    options = names.NICKNAMES.get(p.first)
    return f"{rng.choice(options)} {p.last}" if options else None


def make_maiden(rng, p: Person, taken: set[str]) -> str:
    """Invent a previous surname. Sets p.maiden_last. Returns 'Mary Johnson'."""
    for _ in range(100):
        maiden = rng.choice(names.LAST_NAMES)
        alias = f"{p.first} {maiden}"
        if maiden != p.last and alias not in taken:
            p.maiden_last = maiden
            return alias
    raise RuntimeError("could not find a free maiden name")


def add_alias(p: Person, text: str, variant: AliasVariant, taken: set[str]) -> bool:
    """Attach an alias unless it would accidentally equal someone else's real name."""
    if text in taken or any(a.text == text for a in p.aliases):
        return False
    p.aliases.append(Alias(text=text, variant=variant))
    return True


# =============================================================================
# The four scenario steps
# =============================================================================

def _plant_shared_names(config, people, pool, taken):
    """Rename person B to have exactly person A's full name.
    Resolvable pairs get clearly different DOB + city, so a good system can split them."""
    rng = rng_for(config.seed, "scenarios:shared")
    n = config.edge_cases.shared_name_pairs
    chosen = rng.sample(pool, n * 2)
    pairs, cases = [], []

    for k in range(n):
        a, b = people[chosen[2 * k]], people[chosen[2 * k + 1]]
        ambiguous = k < config.edge_cases.ambiguous_shared_pairs

        # B takes A's name. Anything derived from B's old name must follow.
        taken.discard(b.full_name)
        b.first, b.last, b.middle_initial = a.first, a.last, None
        b.aliases = [Alias(text=b.full_name, variant=AliasVariant.CANONICAL)]
        if b.email:
            b.email = gen.make_email(rng, b.first, b.last)
        if b.credentials:
            b.credentials = gen.make_credentials(rng, b.first, b.last)

        if not ambiguous:
            # Guarantee distinguishing evidence exists.
            a.dob = a.dob or gen.make_dob(rng)
            b.dob = gen.make_dob(rng)
            while b.dob.year == a.dob.year:
                b.dob = gen.make_dob(rng)
            if a.address and b.address and a.address.city == b.address.city:
                city, state, zip3 = rng.choice([c for c in names.CITIES if c[0] != a.address.city])
                b.address.city, b.address.state, b.address.zip = city, state, f"{zip3}{rng.randint(0, 99):02d}"

        pairs.append(SharedPair(a=a.person_id, b=b.person_id, ambiguous=ambiguous))
        kind = EdgeCaseKind.AMBIGUOUS_SHARED_NAME if ambiguous else EdgeCaseKind.SHARED_NAME
        cases.append(EdgeCase(
            case_id=f"EC_{kind.value}_{k:02d}",
            kind=kind,
            person_ids=[a.person_id, b.person_id],
            expected_outcome="review" if ambiguous else "keep_separate",
            note=(f"Two different people named {a.full_name}. "
                  + ("Documents give no distinguishing evidence: a correct system escalates to a human."
                     if ambiguous else
                     f"DOBs differ ({a.dob} vs {b.dob}): a correct system must NOT merge them.")),
        ))
    return pairs, cases, set(chosen)


def _plant_name_variants(config, people, pool, taken):
    """Give each chosen person 2-3 extra names. A correct system merges them all."""
    rng = rng_for(config.seed, "scenarios:variants")
    # Prefer people with nicknames available, so the nickname case is well covered.
    with_nick = [i for i in pool if people[i].first in names.NICKNAMES]
    without = [i for i in pool if people[i].first not in names.NICKNAMES]
    n = config.edge_cases.name_variants
    n_nick = min(len(with_nick), (n * 2) // 3)
    chosen = rng.sample(with_nick, n_nick) + rng.sample(without, n - n_nick)

    cases = []
    for k, i in enumerate(chosen):
        p = people[i]
        recipes = ["initials", "typo", "order_swap", "maiden"]
        if p.first in names.NICKNAMES:
            recipes.insert(0, "nickname")
        for recipe in rng.sample(recipes, rng.randint(2, 3)):
            if recipe == "nickname":
                add_alias(p, make_nickname(rng, p), AliasVariant.NICKNAME, taken)
            elif recipe == "initials":
                add_alias(p, make_initials(p), AliasVariant.INITIALS, taken)
            elif recipe == "typo":
                add_alias(p, make_typo(rng, p), AliasVariant.TYPO, taken)
            elif recipe == "order_swap":
                add_alias(p, make_order_swap(rng, p), AliasVariant.ORDER_SWAP, taken)
            elif recipe == "maiden":
                add_alias(p, make_maiden(rng, p, taken), AliasVariant.MAIDEN, taken)

        cases.append(EdgeCase(
            case_id=f"EC_name_variant_{k:02d}",
            kind=EdgeCaseKind.NAME_VARIANT,
            person_ids=[p.person_id],
            expected_outcome="merge",
            note="Same person under: " + " | ".join(a.text for a in p.aliases),
        ))
    return [people[i].person_id for i in chosen], cases, set(chosen)


def _plant_partial_chains(config, people, pool, taken):
    """Pick people WITH an SSN. Planner puts the full SSN in one doc and
    'SSN ending XXXX' + a different name form in another. Correct outcome: merge."""
    rng = rng_for(config.seed, "scenarios:chains")
    candidates = [i for i in pool if people[i].ssn]
    chosen = rng.sample(candidates, config.edge_cases.partial_id_chains)

    cases = []
    for k, i in enumerate(chosen):
        p = people[i]
        # The second document should use a different name form, to make linking harder.
        alias = make_nickname(rng, p) or make_initials(p)
        variant = AliasVariant.NICKNAME if p.first in names.NICKNAMES else AliasVariant.INITIALS
        add_alias(p, alias, variant, taken)
        cases.append(EdgeCase(
            case_id=f"EC_partial_id_chain_{k:02d}",
            kind=EdgeCaseKind.PARTIAL_ID_CHAIN,
            person_ids=[p.person_id],
            expected_outcome="merge",
            note=f"Full SSN with '{p.full_name}' in one doc; only last-4 '{p.ssn[-4:]}' with '{alias}' in another.",
        ))
    return [people[i].person_id for i in chosen], cases


def _pick_roster(config, people):
    """Anyone can be on the big roster — it overlaps with all other cases, like real exports do."""
    rng = rng_for(config.seed, "scenarios:roster")
    chosen = sorted(rng.sample(range(len(people)), config.edge_cases.roster_size))
    ids = [people[i].person_id for i in chosen]
    case = EdgeCase(
        case_id="EC_multi_person_document_00",
        kind=EdgeCaseKind.MULTI_PERSON_DOCUMENT,
        person_ids=ids,
        expected_outcome="extract_all",
        note=f"One spreadsheet exposing {len(ids)} people at once.",
    )
    return ids, case


# =============================================================================
# Main entry point
# =============================================================================

def build_scenarios(config: Config, people: list[Person], staff: list[Person]) -> Scenarios:
    """Run all four steps. Does not modify the input list (works on a copy)."""
    people = [p.model_copy(deep=True) for p in people]
    taken = {p.full_name for p in people + staff}      # names nobody else may accidentally get
    pool = list(range(len(people)))                     # people not yet used by a scenario

    pairs, shared_cases, used = _plant_shared_names(config, people, pool, taken)
    pool = [i for i in pool if i not in used]

    variant_ids, variant_cases, used = _plant_name_variants(config, people, pool, taken)
    pool = [i for i in pool if i not in used]

    chain_ids, chain_cases = _plant_partial_chains(config, people, pool, taken)
    roster_ids, roster_case = _pick_roster(config, people)

    return Scenarios(
        people=people,
        edge_cases=shared_cases + variant_cases + chain_cases + [roster_case],
        shared_pairs=pairs,
        variant_ids=variant_ids,
        chain_ids=chain_ids,
        roster_ids=roster_ids,
    )
