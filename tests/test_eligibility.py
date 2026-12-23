from app.eligibility import is_valid_email
from app.salesforce import soql_literal, soql_in, valid_field

def test_email_validation():
    assert is_valid_email("person@example.com")
    assert not is_valid_email("bad-email")
    assert not is_valid_email("person@localhost")
    assert is_valid_email(" person@example.com ")  # surrounding spaces are normalized before eligibility checks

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
