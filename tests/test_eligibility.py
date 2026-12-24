from app.eligibility import has_email_address
from app.salesforce import soql_literal, soql_in, valid_field

def test_email_presence_matches_original_nextjs_eligibility_rule():
    assert has_email_address("person@example.com")
    # The original Next.js app checks for a non-empty Email value; it does not
    # apply a separate syntax or public-domain validation rule.
    assert has_email_address("bad-email")
    assert has_email_address("person@localhost")
    assert has_email_address(" person@example.com ")
    assert not has_email_address("   ")

def test_soql_literal_escapes_quotes_and_backslashes():
    assert soql_literal("O'Reilly") == "'O\\'Reilly'"
    assert soql_literal("a\\b") == "'a\\\\b'"

def test_soql_in_serializes_values():
    assert soql_in(["US", "India"]) == "('US','India')"

def test_salesforce_field_api_name_validation():
    assert valid_field("Country__c") == "Country__c"
    try:
        valid_field("Name FROM User")
        assert False, "unsafe field should fail"
    except ValueError:
        pass
