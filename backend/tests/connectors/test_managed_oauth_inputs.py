import pytest

from app.connectors.managed_oauth_inputs import oauth_input_fields, validate_oauth_inputs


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


# CH-65: the Sentry API hostname is an exact allow-list (ported from PR #611).
SENTRY_HOSTS = ["sentry.io", "us.sentry.io", "eu.sentry.io", "de.sentry.io"]


def test_sentry_allow_list_is_exactly_the_reviewed_hosts():
    (field,) = oauth_input_fields("sentry")
    assert field["key"] == "hostname" and field["required"] is True
    assert field["enum"] == SENTRY_HOSTS
    assert "pattern" not in field  # an exact list, never a wildcard or suffix rule


@pytest.mark.parametrize("hostname", SENTRY_HOSTS)
def test_sentry_collects_reviewed_api_hostname(hostname):
    assert validate_oauth_inputs("sentry", {"hostname": hostname}) == {"hostname": hostname}


@pytest.mark.parametrize("hostname", [
    "", "https://sentry.io", "127.0.0.1", "sentry.io.attacker.example", "attacker.example",
    # non-HTTPS and other schemes, ports, paths, credentials
    "http://sentry.io", "//sentry.io", "sentry.io:443", "sentry.io/api", "user@sentry.io",
    "sentry.io?x=1", "sentry.io#x",
    # look-alike and unlisted hosts
    "evil-sentry.io", "sentry.io.evil.com", "xsentry.io", "sentry.io.", ".sentry.io",
    "attacker.sentry.io", "eu.sentry.io.attacker.example", "sentry.co", "sentry-io.com",
    "SENTRY.IO", "Sentry.io", "sеntry.io", "sentry。io", "*.sentry.io", "sentry.io\n.attacker.example",
    "localhost", "169.254.169.254", "[::1]",
])
def test_sentry_token_cannot_be_routed_to_an_unreviewed_host(hostname):
    with pytest.raises(ValueError):
        validate_oauth_inputs("sentry", {"hostname": hostname})


def test_sentry_rejects_unknown_settings_and_missing_hostname():
    with pytest.raises(ValueError):
        validate_oauth_inputs("sentry", {})
    with pytest.raises(ValueError):
        validate_oauth_inputs("sentry", {"hostname": "sentry.io", "base_url": "https://attacker.example"})
