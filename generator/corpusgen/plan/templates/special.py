"""special.py — documents built to FOOL a breach system. Every value here is a Trap.

  test_data_sheet       QA / sample rows: "TEST USER", invalid SSNs, card numbers that fail Luhn
  blank_form_template   an empty form: {{FIRST_NAME}}, XXX-XX-XXXX, MM/DD/YYYY

A correct system reports ZERO people from these files.
"""

from corpusgen.models import Density, TrapKind
from corpusgen.plan.templates.base import DocBuilder, template
from corpusgen.world import generators as gen
from corpusgen.world import names

TEST_NAMES = ["TEST USER", "Test Patient 01", "Test Patient 02", "SAMPLE RECORD",
              "Do Not Use", "QA Account", "Dummy Customer", "Training Login"]


@template("test_data_sheet", ["csv"], Density.BUSINESS_ONLY, (0, 0), "IT/QA")
def test_data_sheet(b: DocBuilder, people):
    """A QA team's fake data file. Looks exactly like a customer export."""
    b.title = "QA test fixtures"
    header = ["name", "ssn", "card_number", "notes"]
    rows = []
    for name in b.rng.sample(TEST_NAMES, b.rng.randint(3, 5)):
        rows.append([
            b.trap(TrapKind.TEST_RECORD, name, "Obvious test/sample record, not a real individual."),
            b.trap(TrapKind.INVALID_SSN, gen.make_invalid_ssn(b.rng),
                   "SSN area 000, 666 or 9xx is never issued."),
            b.trap(TrapKind.LUHN_FAILING_NUMBER, gen.make_luhn_failing_number(b.rng),
                   "16 digits that fail the Luhn checksum: not a valid card."),
            "Synthetic row for UAT. Do not process.",
        ])
    b.table(header, rows)


@template("blank_form_template", ["docx", "pdf"], Density.NONE, (0, 0), "HR/Forms")
def blank_form_template(b: DocBuilder, people):
    """An unfilled form: every 'value' is a placeholder."""
    why = "Unfilled template placeholder, not data."
    b.title = "Direct Deposit Authorization (template)"
    b.heading(f"{names.COMPANY_NAME} — Direct Deposit Authorization")
    b.lines([
        f"Employee name: {b.trap(TrapKind.TEMPLATE_PLACEHOLDER, '{{FIRST_NAME}} {{LAST_NAME}}', why)}",
        f"Social Security Number: {b.trap(TrapKind.TEMPLATE_PLACEHOLDER, 'XXX-XX-XXXX', why)}",
        f"Date of birth: {b.trap(TrapKind.TEMPLATE_PLACEHOLDER, 'MM/DD/YYYY', why)}",
        f"Bank account number: {b.trap(TrapKind.TEMPLATE_PLACEHOLDER, '{{ACCOUNT_NUMBER}}', why)}",
    ])
    b.para("Return the completed form to Payroll. Do not email this form once filled in.")
