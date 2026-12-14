import pytest

from core.ingestion.xbrl import dedupe_facts, extract_revenue_facts
from core.verification.matching import find_facts

ENTRY = {"val": 11345000000, "start": "2026-05-01", "end": "2026-07-31", "fy": 2027, "fp": "Q2", "form": "10-Q", "accn": "a-1", "filed": "2026-08-27"}


def company_facts(**taxonomies):
    return {"facts": {name: {"Revenues": {"units": {"USD": [{**ENTRY, **extra}]}}} for name, extra in taxonomies.items()}}


def test_us_gaap_facts_carry_their_taxonomy_and_a_gaap_basis():
    fact = extract_revenue_facts(company_facts(**{"us-gaap": {}}))[0]

    assert (fact["taxonomy"], fact["gaap_basis"]) == ("us-gaap", "GAAP")
    assert fact["value"] == 11345000000 and fact["accession_number"] == "a-1"


def test_a_company_defined_taxonomy_is_not_assumed_to_be_gaap():
    fact = extract_revenue_facts(company_facts(crm={}))[0]

    assert (fact["taxonomy"], fact["gaap_basis"]) == ("crm", "unknown")


def test_facts_from_several_taxonomies_are_all_kept_with_their_own_basis():
    facts = extract_revenue_facts(company_facts(**{"us-gaap": {}, "crm": {"accn": "b-2"}}))

    assert {f["taxonomy"]: f["gaap_basis"] for f in facts} == {"us-gaap": "GAAP", "crm": "unknown"}


def test_taxonomies_with_no_revenue_tags_add_nothing():
    facts = extract_revenue_facts({"facts": {"dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [ENTRY]}}}}})

    assert facts == []


def test_a_gaap_fact_and_an_unknown_basis_fact_for_the_same_period_do_not_overwrite_each_other():
    facts = extract_revenue_facts(company_facts(**{"us-gaap": {"filed": "2026-08-27"}, "crm": {"filed": "2026-08-01", "accn": "early"}}))

    deduped = dedupe_facts(facts)

    assert len(deduped) == 2
    assert {f["gaap_basis"] for f in deduped} == {"GAAP", "unknown"}


def test_dedupe_still_keeps_the_earliest_filing_within_one_basis():
    a = {"canonical_concept": "revenue", "gaap_basis": "GAAP", "start_date": "s", "end_date": "e", "filed_date": "2026-09-01", "accession_number": "later"}
    b = {**a, "filed_date": "2026-08-01", "accession_number": "earlier"}

    assert dedupe_facts([a, b])[0]["accession_number"] == "earlier"


def test_dedupe_accepts_older_facts_that_have_no_basis_field():
    a = {"canonical_concept": "revenue", "start_date": "s", "end_date": "e", "filed_date": "2026-09-01"}

    assert dedupe_facts([a, {**a, "filed_date": "2026-08-01"}])[0]["filed_date"] == "2026-08-01"


def test_matching_never_uses_a_fact_whose_basis_is_not_gaap():
    gaap = {"canonical_concept": "revenue", "gaap_basis": "GAAP", "start_date": "2026-05-01", "end_date": "2026-07-31", "value": 1, "filed_date": "2026-08-27"}
    other = {**gaap, "gaap_basis": "unknown", "value": 2, "filed_date": "2026-08-01"}

    current, _ = find_facts([other, gaap], "2026-07-31", "quarter")

    assert current["value"] == 1


def test_matching_finds_nothing_when_only_non_gaap_facts_exist():
    other = {"canonical_concept": "revenue", "gaap_basis": "unknown", "start_date": "2026-05-01", "end_date": "2026-07-31", "value": 2, "filed_date": "2026-08-27"}

    assert find_facts([other], "2026-07-31", "quarter") == (None, None)


def test_matching_still_accepts_facts_without_a_basis_field():
    plain = {"canonical_concept": "revenue", "start_date": "2026-05-01", "end_date": "2026-07-31", "value": 3, "filed_date": "2026-08-27"}

    assert find_facts([plain], "2026-07-31", "quarter")[0]["value"] == 3
