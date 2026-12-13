"""base.py — the toolkit every template uses.

The key idea: a template never writes PII as plain text. It ASKS the builder:

    ssn_text = b.field(person, E.SSN, Placement.PROSE)

and the builder does three things at once:
    1. picks how it looks       (formats.py:  "123 45 6789")
    2. writes the notebook entry (a Plant with surface + normalized + placement)
    3. returns the text for the template to put in a sentence

So the answer key can never drift from the content: they are made by the same call.

The builder also obeys DIRECTIVES from the planner, e.g.
    "in this document, show P0017 only as 'Patty Allen' and only the last 4 of her SSN"
    "this document is ambiguous: show names and medical info only"
"""

import random
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

from corpusgen.config import Config
from corpusgen.models import (
    AliasVariant, Block, Density, ElementType, Person, Placement, Plant, Trap, TrapKind,
)
from corpusgen.plan import formats
from corpusgen.seeding import rng_for
from corpusgen.world import names

E = ElementType

# File types whose content exists only as pixels.
IMAGE_TYPES = {"scanned_pdf", "png"}
# File types whose tables are spreadsheet cells.
SHEET_TYPES = {"xlsx", "csv"}
# In an ambiguous shared-name document only these may appear (nothing that tells the two apart).
AMBIGUOUS_ALLOWED = {E.NAME, E.MEDICAL}


# ---- Sentence banks: ready-made filler so documents read naturally ------------------

SENTENCES = {
    "hr_opening": [
        "Thank you for completing your onboarding paperwork.",
        "We are writing to confirm the details of your benefits enrollment.",
        "Please review the information below and notify HR of any errors.",
        "As part of our annual records review, we have updated your employee file.",
    ],
    "hr_closing": [
        "If any of this information is incorrect, please contact Human Resources within 14 days.",
        "Please keep this letter for your records.",
        "We look forward to working with you.",
        "Questions can be directed to the HR service desk.",
    ],
    "support_opening": [
        "Thanks for reaching out to Northwind Meridian support.",
        "I'm following up on the billing question you raised on the phone.",
        "We received your request and have reviewed your account.",
    ],
    "support_closing": [
        "Let us know if there's anything else we can help with.",
        "Your case has been updated and no further action is needed.",
        "Please reply to this email if the issue continues.",
    ],
    "claim_note": [
        "Claim submitted for review. Supporting documentation attached.",
        "Pre-authorization requested. Awaiting physician notes.",
        "Follow-up visit scheduled. Patient advised to continue current treatment.",
    ],
}


# ---- Directives: what the planner tells the builder about a person in THIS document ------

@dataclass
class Directive:
    alias: str | None = None          # force this exact name form
    ssn_mode: str = "full"            # "full" | "last4" | "none"
    ambiguous: bool = False           # only name + medical allowed


# ---- The builder -------------------------------------------------------------------------

@dataclass
class DocBuilder:
    doc_id: str
    file_type: str
    rng: random.Random
    config: Config
    staff: list[Person]
    directives: dict[str, Directive] = field(default_factory=dict)

    title: str = ""
    blocks: list[Block] = field(default_factory=list)
    plants: list[Plant] = field(default_factory=list)
    traps: list[Trap] = field(default_factory=list)
    meta: dict[str, str] = field(default_factory=dict)
    used_filler: set[str] = field(default_factory=set)

    # ---- placement -------------------------------------------------------------------

    def where(self, placement: Placement) -> Placement:
        """Scans and screenshots hold everything as pixels; sheets hold tables as cells."""
        if self.file_type in IMAGE_TYPES:
            return Placement.IMAGE
        if placement == Placement.TABLE and self.file_type in SHEET_TYPES:
            return Placement.CELL
        return placement

    def _directive(self, p: Person) -> Directive:
        return self.directives.get(p.person_id, Directive())

    # ---- writing PII (always recorded) -------------------------------------------------

    def _record(self, p: Person, element: ElementType, shown: formats.Shown,
                placement: Placement, variant: AliasVariant | None = None) -> str:
        self.plants.append(Plant(
            plant_id=f"{self.doc_id}:p{len(self.plants):03d}",
            doc_id=self.doc_id,
            person_id=p.person_id,
            element=element,
            surface=shown.surface,
            normalized=shown.normalized,
            placement=self.where(placement),
            alias_variant=variant,
            ambiguous=self._directive(p).ambiguous,
        ))
        return shown.surface

    def name(self, p: Person, placement: Placement = Placement.PROSE) -> str:
        """Write a person's name, using the forced alias or a dice-picked one."""
        d = self._directive(p)
        if d.alias:
            alias = next(a for a in p.aliases if a.text == d.alias)
        elif len(p.aliases) > 1 and self.rng.random() < 0.5:
            alias = self.rng.choice(p.aliases[1:])           # a variant, half the time
        else:
            alias = p.aliases[0]                              # the real name
        return self._record(p, E.NAME, formats.show_name(alias.text, p), placement, alias.variant)

    def field(self, p: Person, element: ElementType,
              placement: Placement = Placement.PROSE) -> str | None:
        """Write one of a person's values, or return None if it must not / cannot appear.
        Templates simply skip the line when they get None."""
        d = self._directive(p)
        if d.ambiguous and element not in AMBIGUOUS_ALLOWED:
            return None
        if element == E.SSN:
            if d.ssn_mode == "none":
                return None
            if d.ssn_mode == "last4":
                element = E.SSN_LAST4
        if not formats.has_value(element, p):
            return None
        # Same dice every time for this (document, element): one system = one format per column.
        style_rng = rng_for(self.config.seed, f"{self.doc_id}:style:{element.value}")
        return self._record(p, element, formats.show(style_rng, element, p), placement)

    # ---- writing look-alikes (never PII, always recorded as traps) -------------------------

    def trap(self, kind: TrapKind, surface: str, why: str) -> str:
        self.traps.append(Trap(
            trap_id=f"{self.doc_id}:t{len(self.traps):03d}",
            doc_id=self.doc_id, kind=kind, surface=surface, why_not_pii=why,
        ))
        return surface

    def staff_signature(self, s: Person) -> str:
        """An employee signature block. By policy it is a TRAP (not an exposure),
        unless corpus.yaml says employee_signature_is_exposure: true."""
        lines = [s.full_name, f"{s.job_title}, {names.COMPANY_NAME}", s.phone, s.email]
        if self.config.policy.employee_signature_is_exposure:
            self._record(s, E.NAME, formats.show_name(s.full_name, s), Placement.SIGNATURE,
                         AliasVariant.CANONICAL)
            self._record(s, E.PHONE, formats.show_as_is(s.phone), Placement.SIGNATURE)
            self._record(s, E.EMAIL, formats.show_as_is(s.email), Placement.SIGNATURE)
        else:
            why = "Staff work contact details in a signature block, not an affected individual."
            self.trap(TrapKind.EMPLOYEE_SIGNATURE, s.full_name, why)
            self.trap(TrapKind.EMPLOYEE_SIGNATURE, s.phone, why)
            self.trap(TrapKind.EMPLOYEE_SIGNATURE, s.email, why)
        return "\n".join(lines)

    # ---- content blocks ------------------------------------------------------------------

    def heading(self, text: str) -> None:
        self.blocks.append(Block(kind="heading", text=text))

    def para(self, text: str) -> None:
        self.blocks.append(Block(kind="paragraph", text=text))

    def lines(self, items: list[str | None]) -> None:
        """A paragraph made of lines, skipping any that came back None."""
        kept = [i for i in items if i]
        if kept:
            self.para("\n".join(kept))

    def table(self, header: list[str], rows: list[list[str]]) -> None:
        self.blocks.append(Block(kind="table", header=header, rows=rows))

    def signature(self, text: str) -> None:
        self.blocks.append(Block(kind="signature", text=text))

    # ---- ordinary text around the PII ------------------------------------------------------

    def filler(self, topic: str, n: int) -> None:
        """Add n paragraphs of ordinary business text (no PII, never in the answer key)."""
        from corpusgen.plan.templates.filler import filler
        for paragraph in filler(self.rng, topic, n, self.used_filler):
            self.para(paragraph)

    def filler_text(self, topic: str, n: int) -> list[str]:
        """Same as filler(), but returns the paragraphs instead of adding them
        (for templates that place them in tables, chats or minutes)."""
        from corpusgen.plan.templates.filler import filler
        return filler(self.rng, topic, n, self.used_filler)

    @property
    def is_long(self) -> bool:
        return self.config.documents.content_length == "long"

    def size(self, short: tuple[int, int], long: tuple[int, int]) -> int:
        """A count that depends on content_length: size((1, 2), (4, 7))."""
        low, high = long if self.is_long else short
        return self.rng.randint(low, high)

    def provider(self) -> str:
        """A clinician's name. Business contact, recorded as a trap (not an exposure)."""
        doctor = self.rng.choice(names.PROVIDERS)
        return self.trap(TrapKind.BUSINESS_CONTACT, doctor,
                         "Treating clinician named on the document, not an affected individual.")

    def clinic(self) -> tuple[str, str]:
        """A clinic name and its business address (address recorded as a trap)."""
        name, address = self.rng.choice(names.CLINICS)
        self.trap(TrapKind.BUSINESS_CONTACT, address, "Clinic business address, not a home address.")
        return name, address

    def repeat_range(self, start: int, end: int) -> None:
        """Record again the entries made between two mark() calls: used when text
        that was already written appears a second time in the same file."""
        for p in list(self.plants[start:end]):
            self.plants.append(p.model_copy(update={"plant_id": f"{self.doc_id}:p{len(self.plants):03d}"}))

    def mark(self) -> int:
        """Remember how many answer-key entries exist right now (see repeat_since)."""
        return len(self.plants)

    def repeat_since(self, start: int) -> None:
        """Record again every entry made since mark(): used when an email QUOTES an
        earlier message, so the same values really appear twice in the file."""
        for p in list(self.plants[start:]):
            self.plants.append(p.model_copy(update={"plant_id": f"{self.doc_id}:p{len(self.plants):03d}"}))

    # ---- small helpers ---------------------------------------------------------------------

    def say(self, bank: str) -> str:
        return self.rng.choice(SENTENCES[bank])

    def pick_staff(self) -> Person:
        return self.rng.choice(self.staff)

    def doc_date(self) -> date:
        """A plausible document date in the year before the breach."""
        return date(2023, self.rng.randint(3, 12), self.rng.randint(1, 28))


# ---- Template registry ---------------------------------------------------------------------

@dataclass
class Template:
    name: str
    file_types: list[str]           # which file types this document can be rendered as
    density: Density
    people: tuple[int, int]         # (min, max) affected individuals it holds
    fill: Callable[[DocBuilder, list[Person]], None]
    folder: str                     # where it lives in the dump: "HR/Letters"


TEMPLATES: dict[str, Template] = {}


def template(name, file_types, density, people, folder):
    """Decorator: put a fill-function into the registry under a name."""
    def register(fill):
        TEMPLATES[name] = Template(name, file_types, density, people, fill, folder)
        return fill
    return register
