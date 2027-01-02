from unittest.mock import patch

import pytest
from fastapi import HTTPException

from app.routers import onboarding


def test_a_database_error_is_logged_and_not_shown(caplog):
    with patch.object(onboarding, "shared_service_client"), \
         patch.object(onboarding, "seed_org_if_needed", side_effect=RuntimeError('duplicate key value violates "agents_pkey"')), \
         pytest.raises(HTTPException) as shown:
        onboarding.bootstrap_org({"user_id": "u"}, "o-1", None)
    assert shown.value.status_code == 500 and "agents_pkey" not in shown.value.detail and "agents_pkey" in caplog.text
