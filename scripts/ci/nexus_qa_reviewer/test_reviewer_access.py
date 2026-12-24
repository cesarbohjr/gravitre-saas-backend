from dataclasses import replace
from uuid import UUID
import pytest

from reviewer_access import (
    ACCEPTANCE_ISSUER, ACCEPTANCE_ORIGIN, Binding, Denied, VerifiedActor, authorize,
)

def ident(i):
    return UUID(int=i)

binding = Binding("qa", ACCEPTANCE_ORIGIN, ACCEPTANCE_ORIGIN, True, ident(1),
                  ident(2), ident(3), ident(4), ident(5))
actor = VerifiedActor(ACCEPTANCE_ISSUER, ident(1), ident(4), "viewer", False)
scope = dict(session=ident(5), operation="inspect", phase="pre", current_phase="pre")

@pytest.mark.parametrize("operation", ["inspect", "acknowledge"])
@pytest.mark.parametrize("phase", ["pre", "post"])
def test_review_only(operation, phase):
    authorize(binding, actor, **(scope | dict(operation=operation, phase=phase, current_phase=phase)))

@pytest.mark.parametrize("changes", [
    {"subject":ident(2)}, {"subject":ident(3)}, {"subject":ident(6)}, {"workspace":ident(6)},
    {"issuer":"https://production.example/auth/v1"}, {"workspace_role":"owner"},
    {"workspace_role":"admin"}, {"workspace_role":"member"}, {"privileged":True},
])
def test_no_identity_or_privilege_substitution(changes):
    with pytest.raises(Denied):
        authorize(binding, replace(actor, **changes), **scope)

@pytest.mark.parametrize("changes", [
    {"app_environment":"production"}, {"database_origin":"https://production.example"},
    {"auth_origin":"https://production.example"}, {"synthetic_only":False},
    {"operator":ident(1)}, {"custodian":ident(1)},
])
def test_runner_pins_fail_closed(changes):
    with pytest.raises(Denied):
        authorize(replace(binding, **changes), actor, **scope)

@pytest.mark.parametrize("changes", [
    {"session":ident(6)}, {"phase":"post"}, {"operation":"mutate"}, {"operation":"execute"},
])
def test_scope_and_operation(changes):
    with pytest.raises(Denied):
        authorize(binding, actor, **(scope | changes))
