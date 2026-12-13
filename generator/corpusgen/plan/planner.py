"""planner.py — Stage 3: decide every document in the dump.

Input : config + the cast with planted scenarios (Stage 2)
Output: a Plan = a list of DocSpecs (one per file, plus email attachments)
        + the edge-case register with doc_ids filled in.

Order of work (each step is one function below):
  1. slots            exact count of each file type, shuffled            -> file_type_slots
  2. one document     template + file type + people -> DocSpec           -> Planner.make_doc
  3. edge cases       roster, partial chains, name variants, shared names -> plan_edge_case_docs
  4. traps            invoices, test sheets, blank forms, sheet photos    -> plan_trap_docs
  5. filler           everything else; every person appears at least once -> plan_filler_docs
  6. attachments      some docs ride inside emails, some in several       -> attach_to_emails
  7. problem files    locked / corrupt / empty / wrong extension          -> mark_problem_files

Guaranteed cases (steps 3-4) are planned BEFORE filler, so the quotas in
corpus.yaml are always met exactly, whatever the dice do afterwards.
"""

import math
from collections import Counter

from pydantic import BaseModel

from corpusgen.config import Config
from corpusgen.models import (
    Density, DocSpec, EdgeCase, EdgeCaseKind, Person, ProblemKind, Role, TrapKind,
)
from corpusgen.plan.templates import TEMPLATES
from corpusgen.plan.templates.base import DocBuilder, Directive
from corpusgen.scenarios import Scenarios
from corpusgen.seeding import rng_for, weighted_choice

# File extension on disk for each file type.
EXTENSION = {"pdf": "pdf", "scanned_pdf": "pdf", "docx": "docx", "xlsx": "xlsx",
             "csv": "csv", "eml": "eml", "html": "html", "txt": "txt", "png": "png"}

SINGLE_TEMPLATES = [n for n, t in TEMPLATES.items() if t.density == Density.SINGLE_PERSON]
# Templates that always show a date of birth (used to make shared-name pairs resolvable).
DOB_TEMPLATES = ["hr_letter", "insurance_claim", "patient_intake", "clinical_progress_note", "onboarding_form"]


class Plan(BaseModel):
    docs: list[DocSpec]
    edge_cases: list[EdgeCase]
    people: list[Person]
    staff: list[Person]


# =============================================================================
# Step 1: exact counts and the shuffled slot list
# =============================================================================

def exact_counts(total: int, mix: dict[str, float]) -> dict[str, int]:
    """Largest-remainder rounding: whole numbers that add up to exactly `total`."""
    raw = {k: total * share for k, share in mix.items()}
    counts = {k: int(v) for k, v in raw.items()}
    missing = total - sum(counts.values())
    by_leftover = sorted(raw, key=lambda k: (-(raw[k] - counts[k]), k))
    for k in by_leftover[:missing]:
        counts[k] += 1
    return counts


def file_type_slots(config: Config) -> list[str]:
    """One entry per top-level file, e.g. ['eml', 'pdf', 'csv', ...], shuffled."""
    counts = exact_counts(config.documents.total, config.documents.file_type_mix)
    slots = [ft for ft in sorted(counts) for _ in range(counts[ft])]
    rng_for(config.seed, "planner:slots").shuffle(slots)
    return slots


# =============================================================================
# Step 2: the Planner object and make_doc
# =============================================================================

class Planner:
    def __init__(self, config: Config, scen: Scenarios, staff: list[Person]):
        self.config = config
        self.scen = scen
        self.staff = staff
        self.people = scen.people
        self.by_id = {p.person_id: p for p in scen.people}
        self.free = Counter(file_type_slots(config))   # top-level slots still available
        self.docs: list[DocSpec] = []
        self.appearances: Counter = Counter()          # person_id -> number of docs

    # ---- slots ---------------------------------------------------------------------

    def take_slot(self, template_name: str, preferred: str | None = None) -> str:
        """Use up one top-level slot of a file type this template can be."""
        options = TEMPLATES[template_name].file_types
        if preferred and self.free[preferred] > 0:
            choice = preferred
        else:
            available = [ft for ft in options if self.free[ft] > 0]
            if not available:
                raise RuntimeError(f"no free slots left for template {template_name} {options}")
            choice = max(available, key=lambda ft: (self.free[ft], ft))   # most room left
        self.free[choice] -= 1
        return choice

    # ---- one document -------------------------------------------------------------------

    def make_doc(self, template_name: str, file_type: str, people: list[Person],
                 directives: dict[str, Directive] | None = None) -> DocSpec:
        """Fill one template and wrap it in a DocSpec. Does NOT use a slot by itself."""
        n = len(self.docs)
        doc_id = f"doc_{n:04d}"
        t = TEMPLATES[template_name]
        b = DocBuilder(doc_id=doc_id, file_type=file_type, rng=rng_for(self.config.seed, doc_id),
                       config=self.config, staff=self.staff, directives=directives or {})
        t.fill(b, people)

        doc = DocSpec(
            doc_id=doc_id,
            file_type=file_type,
            template=template_name,
            path=f"{t.folder}/{template_name}_{n:04d}.{EXTENSION[file_type]}",
            density=t.density,
            title=b.title,
            blocks=b.blocks, plants=b.plants, traps=b.traps, meta=b.meta,
        )
        if file_type == "scanned_pdf":
            doc.scan_difficulty = weighted_choice(rng_for(self.config.seed, f"{doc_id}:scan"),
                                                  self.config.scans.difficulty_mix)
        self.docs.append(doc)
        for pid in {pl.person_id for pl in doc.plants}:
            self.appearances[pid] += 1
        return doc

    def add(self, template_name: str, people: list[Person], directives=None,
            preferred: str | None = None) -> DocSpec:
        """Take a top-level slot and make the document in it."""
        file_type = self.take_slot(template_name, preferred)
        return self.make_doc(template_name, file_type, people, directives)

    def individuals(self) -> list[Person]:
        return [p for p in self.people if p.role == Role.INDIVIDUAL]


# =============================================================================
# Step 3: guaranteed edge-case documents
# =============================================================================

def plan_edge_case_docs(pl: Planner, cases: dict[str, EdgeCase]) -> None:
    rng = rng_for(pl.config.seed, "planner:edge")
    ec = pl.config.edge_cases

    # -- The big roster: one spreadsheet, 80 people. --------------------------------------
    roster = [pl.by_id[i] for i in pl.scen.roster_ids]
    doc = pl.add("payroll_export", roster, preferred="xlsx")
    cases["EC_multi_person_document_00"].doc_ids.append(doc.doc_id)

    # -- Small rosters: 10-25 people each. -------------------------------------------------
    for _ in range(ec.small_rosters):
        group = rng.sample(pl.individuals(), rng.randint(10, 25))
        pl.add(rng.choice(["customer_export", "payroll_export"]), group, preferred="csv")

    # -- Partial-SSN chains: full SSN under the real name, then last-4 under another name. --
    for k, pid in enumerate(pl.scen.chain_ids):
        p = pl.by_id[pid]
        case = cases[f"EC_partial_id_chain_{k:02d}"]
        full = pl.add("hr_letter", [p], {pid: Directive(alias=p.full_name, ssn_mode="full")})
        partial = pl.add("support_email", [p], {pid: Directive(alias=p.aliases[-1].text, ssn_mode="last4")})
        case.doc_ids += [full.doc_id, partial.doc_id]

    # -- Name variants: one document per name form, each forced to use that form. --------------
    for k, pid in enumerate(pl.scen.variant_ids):
        p = pl.by_id[pid]
        case = cases[f"EC_name_variant_{k:02d}"]
        for alias in p.aliases:
            template = rng.choice(SINGLE_TEMPLATES)
            doc = pl.add(template, [p], {pid: Directive(alias=alias.text)})
            case.doc_ids.append(doc.doc_id)

    # -- Shared names. --------------------------------------------------------------------------
    for k, pair in enumerate(pl.scen.shared_pairs):
        kind = EdgeCaseKind.AMBIGUOUS_SHARED_NAME if pair.ambiguous else EdgeCaseKind.SHARED_NAME
        case = cases[f"EC_{kind.value}_{k:02d}"]
        for pid in (pair.a, pair.b):
            p = pl.by_id[pid]
            if pair.ambiguous:
                # A claims email that names this person but shows nothing that tells the two apart.
                others = rng.sample([q for q in pl.individuals()
                                     if q.person_id not in (pair.a, pair.b)], rng.randint(1, 2))
                doc = pl.add("claims_thread", [p] + others, {pid: Directive(ambiguous=True)})
            else:
                # A document that always shows the (different) date of birth.
                doc = pl.add(rng.choice(DOB_TEMPLATES), [p], {pid: Directive(alias=p.full_name)})
            case.doc_ids.append(doc.doc_id)


# =============================================================================
# Step 3b: one of each big export, so every export type is always present
# =============================================================================

EXPORT_TEMPLATES = ["crm_case_export", "claims_export", "incident_export", "payroll_register"]


def plan_export_docs(pl: Planner) -> None:
    rng = rng_for(pl.config.seed, "planner:exports")
    individuals = pl.individuals()
    for name in EXPORT_TEMPLATES:
        size = min(len(individuals), rng.randint(25, 45))
        pl.add(name, rng.sample(individuals, size))


# =============================================================================
# Step 4: trap documents, until every trap quota in corpus.yaml is met
# =============================================================================

def trap_counts(docs: list[DocSpec]) -> Counter:
    return Counter(t.kind for d in docs for t in d.traps)


def plan_trap_docs(pl: Planner) -> None:
    q = pl.config.traps

    def need(kind: TrapKind, quota: int) -> bool:
        return trap_counts(pl.docs)[kind] < quota

    while need(TrapKind.SSN_LIKE_ORDER_NUMBER, q.ssn_like_order_numbers):
        pl.add("vendor_invoice", [])
    while (need(TrapKind.TEST_RECORD, q.test_records)
           or need(TrapKind.INVALID_SSN, q.invalid_ssns)
           or need(TrapKind.LUHN_FAILING_NUMBER, q.luhn_failing_numbers)):
        pl.add("test_data_sheet", [])
    while need(TrapKind.TEMPLATE_PLACEHOLDER, q.template_placeholders):
        pl.add("blank_form_template", [])

    # Photos of spreadsheets: a claims batch rendered as a PNG (all PII becomes pixels).
    rng = rng_for(pl.config.seed, "planner:sheet_photos")
    for _ in range(pl.config.problem_files.spreadsheet_image):
        pl.free["png"] -= 1
        group = rng.sample(pl.individuals(), rng.randint(3, 5))
        doc = pl.make_doc("claims_batch", "png", group)
        doc.problem = ProblemKind.SPREADSHEET_IMAGE


# =============================================================================
# Step 5: filler — everything else; nobody is left out
# =============================================================================

def plan_filler_docs(pl: Planner) -> None:
    rng = rng_for(pl.config.seed, "planner:filler")
    density_mix = pl.config.documents.pii_density
    # Filler never re-creates the special trap docs; those were planned in step 4.
    special = {"test_data_sheet", "blank_form_template"}

    slots = [ft for ft in file_type_slots(pl.config) if True]   # same shuffled order as step 1
    for ft in slots:
        if pl.free[ft] <= 0:
            continue
        pl.free[ft] -= 1

        # Densities that have at least one template for this file type.
        usable = {}
        for d, share in density_mix.items():
            names = [n for n, t in TEMPLATES.items()
                     if t.density.value == d and ft in t.file_types and n not in special]
            if names:
                usable[d] = share
        density = weighted_choice(rng, usable)
        template = rng.choice(sorted(n for n, t in TEMPLATES.items()
                                     if t.density.value == density and ft in t.file_types
                                     and n not in special))
        low, high = TEMPLATES[template].people
        high = min(high, 25)                       # only the planned roster has 80 people
        count = rng.randint(low, high) if high else 0

        # People who have appeared least go first: everyone ends up in at least one doc.
        pool = sorted(pl.individuals(), key=lambda p: (pl.appearances[p.person_id], rng.random()))
        pl.make_doc(template, ft, pool[:count])

    missing = [p.person_id for p in pl.individuals() if pl.appearances[p.person_id] == 0]
    if missing:
        raise RuntimeError(f"{len(missing)} people never appear in any document: {missing[:5]}...")


# =============================================================================
# Step 6: attachments
# =============================================================================

def attach_to_emails(pl: Planner, cases: list[EdgeCase]) -> None:
    """About a third of emails carry an attachment about the same people.
    Some attachments are byte-identical across several emails (tests dedupe)."""
    rng = rng_for(pl.config.seed, "planner:attach")
    emails = [d for d in pl.docs if d.file_type == "eml" and not d.parent_ids]
    by_id = pl.by_id

    def link(email: DocSpec, att: DocSpec) -> None:
        email.attachment_ids.append(att.doc_id)
        att.parent_ids.append(email.doc_id)

    # Shared (identical) attachments, in groups of 3 emails.
    shared_n = pl.config.edge_cases.duplicate_attachments
    groups = math.ceil(shared_n / 3)
    chosen = rng.sample(emails, shared_n)
    for g in range(groups):
        members = chosen[g * 3:(g + 1) * 3]
        people = rng.sample(pl.individuals(), 3)
        att = pl.make_doc("claims_batch", "xlsx", people)
        att.path = f"attachments/{att.doc_id}.xlsx"
        for email in members:
            link(email, att)
        cases.append(EdgeCase(
            case_id=f"EC_duplicate_attachment_{g:02d}",
            kind=EdgeCaseKind.DUPLICATE_ATTACHMENT,
            person_ids=[p.person_id for p in people],
            doc_ids=[att.doc_id] + [e.doc_id for e in members],
            expected_outcome="deduplicate",
            note=f"One identical attachment inside {len(members)} emails: process it once, count it once.",
        ))

    # Ordinary attachments about the people already in the email.
    for email in emails:
        if email in chosen or rng.random() > 0.33:
            continue
        people = [by_id[i] for i in dict.fromkeys(p.person_id for p in email.plants)
                  if i in by_id and by_id[i].role == Role.INDIVIDUAL]
        if len(people) == 1:
            att = pl.make_doc(rng.choice(["hr_letter", "insurance_claim"]),
                              rng.choice(["pdf", "docx"]) if True else "pdf", people)
            if att.template == "insurance_claim" and att.file_type == "docx":
                att.file_type = "pdf"
                att.path = att.path.replace(".docx", ".pdf")
        elif len(people) > 1:
            att = pl.make_doc("claims_batch", "xlsx", people[:5])
        else:
            att = pl.make_doc("policy_doc", "pdf", [])
        att.path = f"attachments/{att.doc_id}.{EXTENSION[att.file_type]}"
        link(email, att)


# =============================================================================
# Step 7: problem files
# =============================================================================

def mark_problem_files(pl: Planner, protected: set[str]) -> None:
    """Break a few ordinary documents. Never touches edge-case documents or emails,
    so the planted cases stay clean."""
    rng = rng_for(pl.config.seed, "planner:problems")
    pf = pl.config.problem_files
    candidates = [d for d in pl.docs
                  if d.doc_id not in protected and not d.parent_ids and not d.attachment_ids
                  and d.problem == ProblemKind.NONE and d.file_type in ("pdf", "docx", "xlsx")]
    # Prefer documents that contain PII: breaking them is what makes the test interesting.
    needed = pf.password_protected + pf.corrupt + pf.wrong_extension + pf.zero_byte
    with_pii = [d for d in candidates if d.plants]
    rich = with_pii if len(with_pii) >= needed else candidates

    # Encryption is done by the PDF renderer, so locked files are picked from PDFs first.
    pdfs = [d for d in rich if d.file_type == "pdf"] or [d for d in candidates if d.file_type == "pdf"]
    if len(pdfs) < pf.password_protected:
        raise RuntimeError("not enough PDF candidates for password-protected files")
    locked = rng.sample(pdfs, pf.password_protected)
    rest = [d for d in rich if d not in locked]
    picked = locked + rng.sample(rest, pf.corrupt + pf.wrong_extension + pf.zero_byte)

    cursor = 0

    def next_docs(n):
        nonlocal cursor
        out = picked[cursor:cursor + n]
        cursor += n
        return out

    for d in next_docs(pf.password_protected):
        d.problem = ProblemKind.PASSWORD_PROTECTED
        d.password = f"NW-{rng.randint(1000, 9999)}"
        for p in d.plants:
            p.recoverable = False
    for d in next_docs(pf.corrupt):
        d.problem = ProblemKind.CORRUPT
        for p in d.plants:
            p.recoverable = False
    for d in next_docs(pf.wrong_extension):
        d.problem = ProblemKind.WRONG_EXTENSION
        d.real_format = d.file_type
        wrong = {"pdf": "docx", "docx": "pdf", "xlsx": "csv"}[d.file_type]
        d.path = d.path.rsplit(".", 1)[0] + "." + wrong
    for d in next_docs(pf.zero_byte):
        d.problem = ProblemKind.ZERO_BYTE
        d.blocks, d.plants, d.traps = [], [], []     # an empty file contains nothing


# =============================================================================
# Main entry point
# =============================================================================

def build_plan(config: Config, scen: Scenarios, staff: list[Person]) -> Plan:
    pl = Planner(config, scen, staff)
    cases = {c.case_id: c.model_copy(deep=True) for c in scen.edge_cases}

    plan_edge_case_docs(pl, cases)                 # step 3
    protected = {d.doc_id for d in pl.docs}         # never break these
    plan_export_docs(pl)                            # step 3b
    plan_trap_docs(pl)                              # step 4
    plan_filler_docs(pl)                            # step 5
    case_list = list(cases.values())
    attach_to_emails(pl, case_list)                 # step 6
    protected |= {d.doc_id for d in pl.docs if d.parent_ids or d.attachment_ids}
    mark_problem_files(pl, protected)               # step 7

    leftover = {ft: n for ft, n in pl.free.items() if n != 0}
    if leftover:
        raise RuntimeError(f"slot accounting is off: {leftover}")
    return Plan(docs=pl.docs, edge_cases=case_list, people=scen.people, staff=staff)
