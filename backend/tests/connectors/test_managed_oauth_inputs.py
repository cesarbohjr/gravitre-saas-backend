import pytest

from app.connectors.managed_oauth_inputs import validate_oauth_inputs


def test_account_config_allows_only_provider_specific_non_secret_fields():
    assert validate_oauth_inputs("servicenow", {"hostname": "acme.service-now.com"}) == {"hostname": "acme.service-now.com"}
    assert validate_oauth_inputs("front", {}) == {}
    with pytest.raises(ValueError):
        validate_oauth_inputs("front", {"oauth_client_secret_override": "secret"})


@pytest.mark.parametrize("value", ["http://localhost", "127.0.0.1", "attacker.com", "acme.service-now.com.attacker.com", "user@acme.service-now.com"])
def test_auth_hostname_cannot_target_arbitrary_origins(value):
    with pytest.raises(ValueError):
        validate_oauth_inputs("servicenow", {"hostname": value})


def test_required_values_and_region_choices_are_validated():
    with pytest.raises(ValueError):
        validate_oauth_inputs("okta", {})
    with pytest.raises(ValueError):
        validate_oauth_inputs("pandadoc", {"region": "attacker.com"})
    assert validate_oauth_inputs("pandadoc", {"region": "pandadoc.eu"}) == {"region": "pandadoc.eu"}


def test_freshservice_subdomain_matches_the_nango_template():
    # NangoHQ/nango providers.yaml freshservice.connection_config.subdomain: ^[a-z0-9_-]+$
    assert validate_oauth_inputs("freshservice", {"subdomain": "acme-msp"}) == {"subdomain": "acme-msp"}
    for value in ("", "acme.freshservice.com", "Acme", "acme/../x", "https://acme", "acme msp"):
        with pytest.raises(ValueError):
            validate_oauth_inputs("freshservice", {"subdomain": value})
    with pytest.raises(ValueError):
        validate_oauth_inputs("freshservice", {"subdomain": "acme", "api_key": "secret"})
