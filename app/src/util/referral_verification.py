"""In-line verification of referral resource addresses and URLs (AUT-18).

Flags incorrect addresses and URLs in a generated referral resource before it
reaches a caseworker. Dependency-free and deterministic by default: URL format
and structural address checks run with no network. Authoritative/network checks
are *injectable* (``url_checker``, ``address_resolver``) so they can be enabled in
production and stubbed in tests.

Traces to production QA errors RG-QA-001 (URL listed as ``/hrm/jobs`` when the
correct path is ``/human-resources/jobs``) and RG-QA-002 (address listed as
"3430 W William Cannon Dr" when the actual address is "701 Tillery St").

Scope: this module *flags only* — it never auto-corrects or drops a resource.
"""

from __future__ import annotations

from typing import Callable, Optional
from urllib.parse import urlparse

from pydantic import BaseModel


class VerificationFlag(BaseModel):
    """A single problem found with a referral field."""

    field: str  # "website" | "address"
    code: str  # machine code, e.g. "URL_UNREACHABLE"
    severity: str  # "info" | "warn" | "error"
    message: str
    value: Optional[str] = None  # what was observed / the offending value


# A url_checker returns None if the URL is reachable/correct, else a short reason.
UrlChecker = Callable[[str], Optional[str]]
# An address_resolver returns the canonical address string if the address is
# found in an authoritative source, or None if it cannot be resolved.
AddressResolver = Callable[[str], Optional[str]]


def _check_url_format(url: str) -> Optional[str]:
    parsed = urlparse(url or "")
    if parsed.scheme not in ("http", "https") or not parsed.netloc or " " in (url or ""):
        return f"not a valid absolute http(s) URL: {url!r}"
    return None


def verify_website(url: Optional[str], url_checker: Optional[UrlChecker] = None) -> list[VerificationFlag]:
    """Flag a malformed website URL, and (if a checker is supplied) an unreachable/wrong one."""
    flags: list[VerificationFlag] = []
    if not url:
        return flags
    fmt_problem = _check_url_format(url)
    if fmt_problem:
        flags.append(VerificationFlag(field="website", code="URL_MALFORMED", severity="error",
                                      message=fmt_problem, value=url))
        return flags
    if url_checker is not None:
        reason = url_checker(url)
        if reason:
            # A live domain returning 4xx on the specific path is the RG-QA-001
            # (wrong path) signal.
            flags.append(VerificationFlag(field="website", code="URL_UNREACHABLE", severity="warn",
                                          message=f"URL may be incorrect: {reason}", value=url))
    return flags


def _street_key(address: str) -> str:
    """Number + first two street tokens, lowercased. Tolerant of city/zip formatting."""
    tokens = [t for t in (address or "").replace(",", " ").split() if t]
    return " ".join(tokens[:3]).lower()


def _looks_like_street_address(address: str) -> bool:
    return len((address or "").split()) >= 2 and any(ch.isdigit() for ch in (address or ""))


def verify_address(address: Optional[str],
                   address_resolver: Optional[AddressResolver] = None) -> list[VerificationFlag]:
    """Flag an unparseable address, and (if a resolver is supplied) an unverified/mismatched one."""
    flags: list[VerificationFlag] = []
    if not address:
        return flags
    if not _looks_like_street_address(address):
        flags.append(VerificationFlag(field="address", code="ADDRESS_UNPARSEABLE", severity="warn",
                                      message=f"Does not look like a street address: {address!r}", value=address))
        return flags
    if address_resolver is not None:
        canonical = address_resolver(address)
        if canonical is None:
            flags.append(VerificationFlag(field="address", code="ADDRESS_UNVERIFIED", severity="warn",
                                          message=f"Address not found in authoritative source: {address!r}",
                                          value=address))
        elif _street_key(canonical) != _street_key(address):
            # Material street-line mismatch — the RG-QA-002 (wrong address) signal.
            flags.append(VerificationFlag(field="address", code="ADDRESS_MISMATCH", severity="error",
                                          message=f"Address {address!r} does not match authoritative record "
                                                  f"{canonical!r}", value=canonical))
    return flags


def verify_resource(resource: dict,
                    url_checker: Optional[UrlChecker] = None,
                    address_resolver: Optional[AddressResolver] = None) -> list[VerificationFlag]:
    """Verify a referral resource and return all flags.

    Expects the resource shape produced by the referral pipeline: a ``website``
    string and an ``addresses`` list of strings.
    """
    flags: list[VerificationFlag] = []
    flags += verify_website(resource.get("website"), url_checker)
    for addr in resource.get("addresses", []) or []:
        flags += verify_address(addr, address_resolver)
    return flags


def has_blocking_flags(flags: list[VerificationFlag]) -> bool:
    """True if any flag is severe enough to warrant withholding/annotating the resource."""
    return any(flag.severity in ("warn", "error") for flag in flags)
