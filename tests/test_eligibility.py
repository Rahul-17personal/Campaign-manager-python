from app.eligibility import EMAIL_RE
from app.salesforce import soql_literal, soql_in, valid_field

def test_email_validation():
    assert EMAIL_RE.fullmatch("person@example.com")
    assert not EMAIL_RE.fullmatch("bad-email")
    assert not EMAIL_RE.fullmatch("person@localhost")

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
