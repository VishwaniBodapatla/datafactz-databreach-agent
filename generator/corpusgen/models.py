"""models.py — the blank forms.

Every stage of the generator fills in these forms:
    Stage 1 (World)     -> Person cards
    Stage 2 (Scenarios) -> adds Aliases to Persons, creates EdgeCase records
    Stage 3 (Planner)   -> DocSpecs, each with Blocks, Plants and Traps
    Stage 4 (Render)    -> fills in Plant.locator and DocSpec.sha256
The manifest (answer key) is just these forms saved to disk.
"""

from datetime import date
from enum import Enum

from pydantic import BaseModel, Field


# =============================================================================
# Fixed lists of allowed values ("enums")
# =============================================================================

class ElementType(str, Enum):
    """Every kind of personal data the generator can plant."""
    NAME = "name"
    SSN = "ssn"
    SSN_LAST4 = "ssn_last4"              # partial: "SSN ending 6789"
    DOB = "dob"
    DRIVERS_LICENSE = "drivers_license"
    PASSPORT = "passport"
    FINANCIAL_ACCOUNT = "financial_account"
    PAYMENT_CARD = "payment_card"
    CARD_LAST4 = "card_last4"            # partial: "card ending 0019"
    MEDICAL = "medical"
    CREDENTIALS = "credentials"
    ADDRESS = "address"
    PHONE = "phone"
    EMAIL = "email"
    HEALTH_INSURANCE_ID = "health_insurance_id"   # member ID on insurance cards, claims, EOBs


# Which exposure-table column each element turns on.
# None = it identifies a person but is not an exposure flag by itself.
EXPOSURE_FLAG = {
    ElementType.NAME: None,
    ElementType.SSN: "ssn",
    ElementType.SSN_LAST4: None,         # helps link people; not a full SSN exposure
    ElementType.DOB: "dob",
    ElementType.DRIVERS_LICENSE: "drivers_license",
    ElementType.PASSPORT: "passport",
    ElementType.FINANCIAL_ACCOUNT: "financial_account",
    ElementType.PAYMENT_CARD: "payment_card",
    ElementType.CARD_LAST4: None,
    ElementType.MEDICAL: "medical",
    ElementType.CREDENTIALS: "credentials",
    ElementType.ADDRESS: "address",
    ElementType.PHONE: "phone",
    ElementType.EMAIL: "email",
    ElementType.HEALTH_INSURANCE_ID: "health_insurance",
}

FLAG_COLUMNS = sorted({f for f in EXPOSURE_FLAG.values() if f})


class AliasVariant(str, Enum):
    """How a name differs from the person's real full name."""
    CANONICAL = "canonical"       # Robert Smith
    NICKNAME = "nickname"         # Bob Smith
    MAIDEN = "maiden"             # Mary Johnson (now Mary Smith)
    INITIALS = "initials"         # R. Smith
    TYPO = "typo"                 # Robret Smith
    ORDER_SWAP = "order_swap"     # Smith, Robert


class Role(str, Enum):
    INDIVIDUAL = "individual"     # an affected person (customer, patient, employee record)
    STAFF = "staff"               # breached company's employee, appears in signatures


class Placement(str, Enum):
    """Where in the document the value sits. Real dumps mix all of these."""
    PROSE = "prose"               # inside a sentence
    TABLE = "table"               # a table in a PDF/DOCX/HTML
    CELL = "cell"                 # a spreadsheet cell
    SIGNATURE = "signature"       # email or letter signature block
    HEADER = "header"             # email headers (From/To)
    IMAGE = "image"               # pixels only: scans and screenshots


class TrapKind(str, Enum):
    """Things that look like PII but are not."""
    SSN_LIKE_ORDER_NUMBER = "ssn_like_order_number"
    INVALID_SSN = "invalid_ssn"
    LUHN_FAILING_NUMBER = "luhn_failing_number"
    TEST_RECORD = "test_record"
    TEMPLATE_PLACEHOLDER = "template_placeholder"
    EMPLOYEE_SIGNATURE = "employee_signature"
    BUSINESS_CONTACT = "business_contact"


class ProblemKind(str, Enum):
    NONE = "none"
    PASSWORD_PROTECTED = "password_protected"
    CORRUPT = "corrupt"
    ZERO_BYTE = "zero_byte"
    WRONG_EXTENSION = "wrong_extension"
    SPREADSHEET_IMAGE = "spreadsheet_image"


class Density(str, Enum):
    """How much personal data a document carries (matches corpus.yaml)."""
    NONE = "none"
    BUSINESS_ONLY = "business_only"
    SINGLE_PERSON = "single_person"
    FEW_PEOPLE = "few_people"
    MANY_PEOPLE = "many_people"


class EdgeCaseKind(str, Enum):
    NAME_VARIANT = "name_variant"
    SHARED_NAME = "shared_name"
    AMBIGUOUS_SHARED_NAME = "ambiguous_shared_name"
    PARTIAL_ID_CHAIN = "partial_id_chain"
    MULTI_PERSON_DOCUMENT = "multi_person_document"
    DUPLICATE_ATTACHMENT = "duplicate_attachment"


# =============================================================================
# Stage 1 forms: the person cards
# =============================================================================

class Alias(BaseModel):
    text: str                     # exactly as it will appear: "Bob Smith"
    variant: AliasVariant


class Address(BaseModel):
    street: str
    city: str
    state: str
    zip: str

    def one_line(self) -> str:
        return f"{self.street}, {self.city}, {self.state} {self.zip}"


class Person(BaseModel):
    """One fake human. All values are the CANONICAL (clean) form.
    Documents may show them differently (123 45 6789); the Plant records that."""
    person_id: str                # "P0042" or "S0003" for staff
    role: Role
    first: str
    last: str
    middle_initial: str | None = None
    maiden_last: str | None = None
    aliases: list[Alias] = Field(default_factory=list)

    # Personal data. None = this person simply doesn't have it.
    dob: date | None = None
    ssn: str | None = None                  # "123-45-6789"
    drivers_license: str | None = None      # "OH-T4821937"
    passport: str | None = None             # "583920174"
    financial_account: str | None = None    # "Fifth Harbor Bank 004417829301"
    payment_card: str | None = None         # "4111110000000019"
    medical: str | None = None              # "Type 2 diabetes (MRN 448120)"
    credentials: str | None = None          # "rsmith81 / Tr0ub4dor!"
    address: Address | None = None
    phone: str | None = None                # "(412) 555-0123"
    email: str | None = None                # "rsmith@example.com"
    health_insurance_id: str | None = None  # "NWM48291736"

    # Staff only
    job_title: str | None = None

    @property
    def full_name(self) -> str:
        return f"{self.first} {self.last}"


# =============================================================================
# Stage 3 forms: the document plans
# =============================================================================

class Block(BaseModel):
    """One piece of a document's content, independent of file type.
    The same blocks can become a PDF, a DOCX, an email body or an HTML page."""
    kind: str                                 # "heading" | "paragraph" | "table" | "signature"
    text: str | None = None                   # heading / paragraph / signature
    header: list[str] | None = None           # table column names
    rows: list[list[str]] | None = None       # table rows


class Plant(BaseModel):
    """ONE notebook entry: this exact value of this person is in this document."""
    plant_id: str                 # "doc_0317:p03"
    doc_id: str
    person_id: str
    element: ElementType
    surface: str                  # as written in the file:   "123 45 6789"
    normalized: str               # clean form for scoring:    "123-45-6789"
    placement: Placement
    alias_variant: AliasVariant | None = None   # only for NAME plants
    locator: str | None = None    # filled by renderer: "page 1", "Sheet1!C14"
    recoverable: bool = True      # False if inside an encrypted/corrupt file
    ambiguous: bool = False       # True if the doc can't tell shared-name people apart


class Trap(BaseModel):
    """A notebook entry for something that looks like PII but must NOT be flagged."""
    trap_id: str
    doc_id: str
    kind: TrapKind
    surface: str
    why_not_pii: str


class DocSpec(BaseModel):
    """The full plan for one file. Renderers follow it exactly."""
    doc_id: str                               # "doc_0317"
    file_type: str                            # "pdf", "eml", ... (from corpus.yaml)
    template: str                             # "hr_letter"
    path: str                                 # "HR/Letters/hr_letter_0317.pdf"
    density: Density
    title: str
    blocks: list[Block] = Field(default_factory=list)
    plants: list[Plant] = Field(default_factory=list)
    traps: list[Trap] = Field(default_factory=list)

    problem: ProblemKind = ProblemKind.NONE
    password: str | None = None               # for password_protected files
    real_format: str | None = None            # for wrong_extension: what it truly is
    scan_difficulty: str | None = None        # "clean" | "medium" | "hard"

    meta: dict[str, str] = Field(default_factory=dict)          # email From/To/Subject
    attachment_ids: list[str] = Field(default_factory=list)     # docs attached to this email
    parent_ids: list[str] = Field(default_factory=list)         # emails this doc is attached to

    sha256: str | None = None                 # filled after rendering


# =============================================================================
# Stage 2 form: the edge-case register
# =============================================================================

class EdgeCase(BaseModel):
    """One deliberately planted tricky situation, and what a correct system should do."""
    case_id: str                              # "EC_shared_name_03"
    kind: EdgeCaseKind
    person_ids: list[str]
    doc_ids: list[str] = Field(default_factory=list)   # filled in by the planner
    expected_outcome: str                     # "merge", "keep_separate", "review", ...
    note: str
