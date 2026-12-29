"""New connections share the certificates this process trusts, and check them as before."""
from __future__ import annotations

import ssl

import httpx

from app.config import get_settings
from app.core.tls import trusted
from app.services import model_selector


def test_it_checks_certificates_and_names_like_httpx_does():
    ours, theirs = trusted(), httpx.create_ssl_context()
    assert ours is trusted()
    assert (ours.verify_mode, ours.check_hostname, ours.minimum_version) == (ssl.CERT_REQUIRED, True, theirs.minimum_version)
    assert ours.cert_store_stats() == theirs.cert_store_stats()


def test_asking_for_the_model_picker_again_builds_no_new_provider_client(monkeypatch):
    monkeypatch.setattr(model_selector, "_model_selector", None)
    settings = get_settings()
    first = model_selector.get_model_selector(settings)
    assert model_selector.get_model_selector(settings) is first
    assert model_selector.get_model_selector() is first
    other = settings.model_copy()
    assert model_selector.get_model_selector(other).settings is other
