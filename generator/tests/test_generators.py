"""Luhn check and the 'fake by construction' safe ranges."""
from corpusgen.seeding import rng_for
from corpusgen.world import generators as gen


def test_cards_pass_luhn_and_traps_fail():
    r = rng_for(42, "test:luhn")
    assert all(gen.is_luhn_valid(gen.make_payment_card(r)) for _ in range(2000))
    assert not any(gen.is_luhn_valid(gen.make_luhn_failing_number(r)) for _ in range(2000))
    assert gen.is_luhn_valid("4111111111111111")


def test_safe_ranges():
    r = rng_for(42, "test:safe")
    for _ in range(500):
        assert gen.make_phone(r)[6:14] in {f"555-01{n:02d}" for n in range(100)}
        assert gen.make_email(r, "Robert", "Smith").split("@")[1] in {"example.com", "example.org", "example.net"}
        area = int(gen.make_ssn(r)[:3])
        assert area not in gen.INVALID_SSN_AREAS
        assert int(gen.make_invalid_ssn(r)[:3]) in gen.INVALID_SSN_AREAS
