"""Tests for in-line referral verification (AUT-18).

Reproduces the production QA errors this ticket traces to:
  - RG-QA-001: URL listed as "/hrm/jobs" when the correct path is "/human-resources/jobs"
  - RG-QA-002: address listed as "3430 W William Cannon Dr" when actual is "701 Tillery St"
and asserts no false positives on the corrected values.
"""

import src.util.referral_verification as rv


# --- URL verification ---------------------------------------------------------


def test_malformed_url_flagged():
    flags = rv.verify_website("city.example.gov/jobs")  # no scheme
    assert len(flags) == 1
    assert flags[0].code == "URL_MALFORMED"
    assert flags[0].severity == "error"


def test_wrong_url_path_flagged_rg_qa_001():
    # Inject a checker that mimics a 404 on the wrong path (no network in tests).
    def checker(url: str):
        return "HTTP 404" if url.endswith("/hrm/jobs") else None

    flags = rv.verify_website("https://city.example.gov/hrm/jobs", url_checker=checker)
    assert len(flags) == 1
    assert flags[0].code == "URL_UNREACHABLE"
    assert "404" in flags[0].message


def test_correct_url_not_flagged():
    def checker(url: str):
        return None  # reachable

    flags = rv.verify_website("https://city.example.gov/human-resources/jobs", url_checker=checker)
    assert flags == []


def test_no_url_no_flags():
    assert rv.verify_website(None) == []


# --- Address verification ------------------------------------------------------


def test_wrong_address_flagged_rg_qa_002():
    def resolver(addr: str):
        # Authoritative source returns the real address regardless of input.
        return "701 Tillery St, Austin, TX 78702"

    flags = rv.verify_address("3430 W William Cannon Dr, Austin, TX 78745", address_resolver=resolver)
    assert len(flags) == 1
    assert flags[0].code == "ADDRESS_MISMATCH"
    assert "701 Tillery St" in (flags[0].value or "")


def test_correct_address_not_flagged():
    def resolver(addr: str):
        return "701 Tillery St, Austin, TX 78702"

    flags = rv.verify_address("701 Tillery St, Austin TX 78702", address_resolver=resolver)
    assert flags == []


def test_unresolvable_address_flagged():
    def resolver(addr: str):
        return None  # not found in authoritative source

    flags = rv.verify_address("999 Nowhere Rd, Austin, TX", address_resolver=resolver)
    assert flags[0].code == "ADDRESS_UNVERIFIED"
    assert flags[0].severity == "warn"


def test_unparseable_address_flagged():
    flags = rv.verify_address("see website")
    assert flags[0].code == "ADDRESS_UNPARSEABLE"


# --- Resource-level integration -----------------------------------------------


def test_verify_resource_collects_url_and_address_flags():
    resource = {
        "name": "City Jobs Office",
        "website": "https://city.example.gov/hrm/jobs",
        "addresses": ["3430 W William Cannon Dr, Austin, TX 78745"],
        "phones": ["512-555-0100"],
    }
    flags = rv.verify_resource(
        resource,
        url_checker=lambda u: "HTTP 404" if u.endswith("/hrm/jobs") else None,
        address_resolver=lambda a: "701 Tillery St, Austin, TX 78702",
    )
    codes = {f.code for f in flags}
    assert "URL_UNREACHABLE" in codes
    assert "ADDRESS_MISMATCH" in codes
    assert rv.has_blocking_flags(flags) is True


def test_clean_resource_has_no_blocking_flags():
    resource = {
        "name": "Tillery Resource Center",
        "website": "https://city.example.gov/human-resources/jobs",
        "addresses": ["701 Tillery St, Austin, TX 78702"],
    }
    flags = rv.verify_resource(
        resource,
        url_checker=lambda u: None,
        address_resolver=lambda a: "701 Tillery St, Austin, TX 78702",
    )
    assert flags == []
    assert rv.has_blocking_flags(flags) is False
