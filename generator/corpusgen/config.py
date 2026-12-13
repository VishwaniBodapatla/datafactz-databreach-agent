"""config.py — reads corpus.yaml and checks it for mistakes.

Usage:
    from corpusgen.config import load_config
    config = load_config("corpus.yaml")
    config.world.people          # -> 160
    config.documents.total       # -> 520
"""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, field_validator, model_validator

# -> This function makes sure that the percentages in dict add up to approximately 1.0

def _check_adds_to_one(mix: dict[str, float]) -> dict[str, float]:
    """A mix of percentages must add up to 1.0 (allowing tiny rounding)."""
    total = sum(mix.values())
    if abs(total - 1.0) > 0.001:
        raise ValueError(f"must add up to 1.0, but adds up to {total:.3f}")
    if any(v < 0 for v in mix.values()):
        raise ValueError("percentages cannot be negative")
    return mix


# ---- One class per section of corpus.yaml ---------------------------------

class WorldConfig(BaseModel):
    people: int
    staff: int
    attribute_rates: dict[str, float]

    @field_validator("attribute_rates")
    @classmethod
    def rates_between_0_and_1(cls, rates):
        for name, rate in rates.items():
            if not 0 <= rate <= 1:
                raise ValueError(f"{name} rate must be between 0 and 1, got {rate}")
        return rates


class DocumentsConfig(BaseModel):
    total: int
    file_type_mix: dict[str, float]
    pii_density: dict[str, float]
    # short = compact documents (fast to build against).
    # long  = realistic: page-long letters, multi-page notes and policies,
    #         3-5 message email threads, exports with hundreds of rows.
    content_length: Literal["short", "long"] = "short"

    @field_validator("file_type_mix", "pii_density")
    @classmethod
    def mix_adds_to_one(cls, mix):
        return _check_adds_to_one(mix)


class EdgeCasesConfig(BaseModel):
    name_variants: int
    shared_name_pairs: int
    ambiguous_shared_pairs: int
    partial_id_chains: int
    roster_size: int
    small_rosters: int
    duplicate_attachments: int


class TrapsConfig(BaseModel):
    ssn_like_order_numbers: int
    invalid_ssns: int
    luhn_failing_numbers: int
    test_records: int
    template_placeholders: int
    employee_signatures: bool


class ProblemFilesConfig(BaseModel):
    password_protected: int
    corrupt: int
    zero_byte: int
    wrong_extension: int
    spreadsheet_image: int

    def total(self) -> int:
        return (self.password_protected + self.corrupt + self.zero_byte
                + self.wrong_extension + self.spreadsheet_image)


class ScansConfig(BaseModel):
    difficulty_mix: dict[str, float]

    @field_validator("difficulty_mix")
    @classmethod
    def mix_adds_to_one(cls, mix):
        return _check_adds_to_one(mix)


class PolicyConfig(BaseModel):
    employee_signature_is_exposure: bool
    report_unrecoverable_separately: bool


# ---- The whole file --------------------------------------------------------

class Config(BaseModel):
    seed: int
    # strict = enforce the brief's minimums (150+ people, 500+ docs).
    # Set strict: false in a small dev corpus; every other check still runs.
    strict: bool = True
    world: WorldConfig
    documents: DocumentsConfig
    edge_cases: EdgeCasesConfig
    traps: TrapsConfig
    problem_files: ProblemFilesConfig
    scans: ScansConfig
    policy: PolicyConfig
    fixed_timestamp: str

    @model_validator(mode="after")
    def settings_make_sense_together(self):
        """Checks that need more than one section at a time."""
        people = self.world.people
        ec = self.edge_cases

        if self.strict and people < 150:
            raise ValueError(f"brief requires 150+ people, got {people} (use strict: false for a dev corpus)")
        if self.strict and self.documents.total < 500:
            raise ValueError(f"brief requires 500+ documents, got {self.documents.total} (use strict: false for a dev corpus)")
        if len(self.documents.file_type_mix) < 6:
            raise ValueError("brief requires at least 6 file types")
        if ec.roster_size > people:
            raise ValueError(f"roster_size ({ec.roster_size}) is bigger than people ({people})")
        if ec.ambiguous_shared_pairs > ec.shared_name_pairs:
            raise ValueError("ambiguous_shared_pairs cannot be more than shared_name_pairs")
        # Shared-name pairs use 2 people each; variants and chains need their own people.
        needed = ec.shared_name_pairs * 2 + ec.name_variants + ec.partial_id_chains
        if needed > people:
            raise ValueError(f"edge cases need {needed} distinct people, only {people} exist")
        if self.problem_files.total() > self.documents.total // 5:
            raise ValueError("more than 20% problem files — the corpus would be mostly broken")
        return self


def load_config(path: str | Path) -> Config:
    """Read corpus.yaml and return a checked Config. Stops with a clear error if wrong."""
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return Config(**raw)
