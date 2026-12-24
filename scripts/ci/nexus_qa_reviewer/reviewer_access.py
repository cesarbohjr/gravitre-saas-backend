"""Offline access contract for the Nexus dummy QA adapter, not a deployed endpoint."""
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

ACCEPTANCE_ORIGIN = "https://aadnwmjzrmbvadszroqt.supabase.co"
ACCEPTANCE_ISSUER = ACCEPTANCE_ORIGIN + "/auth/v1"

class Denied(PermissionError):
    pass

@dataclass(frozen=True)
class VerifiedActor:
    # Must be built from verified Auth server response and current database
    # membership, never token user metadata or browser fields.
    issuer: str
    subject: UUID
    workspace: UUID
    workspace_role: str
    privileged: bool

@dataclass(frozen=True)
class Binding:
    # Fixed by the trusted runner when arming one synthetic session.
    app_environment: str
    auth_origin: str
    database_origin: str
    synthetic_only: bool
    reviewer: UUID
    operator: UUID
    custodian: UUID
    workspace: UUID
    session: UUID

def authorize(binding: Binding, actor: VerifiedActor, *, session: UUID,
              operation: Literal["inspect", "acknowledge", "refuse"],
              phase: Literal["pre", "post"], current_phase: Literal["pre", "post"]) -> None:
    """Access guard only; the existing controller still decides order and freshness."""
    if not (
        binding.app_environment == "qa"
        and binding.auth_origin == ACCEPTANCE_ORIGIN
        and binding.database_origin == ACCEPTANCE_ORIGIN
        and binding.synthetic_only is True
        and len({binding.reviewer, binding.operator, binding.custodian}) == 3
        and actor.issuer == ACCEPTANCE_ISSUER
        and actor.subject == binding.reviewer
        and actor.workspace == binding.workspace
        and actor.workspace_role == "viewer"
        and actor.privileged is False
        and session == binding.session
        and operation in {"inspect", "acknowledge", "refuse"}
        and phase in {"pre", "post"} and phase == current_phase
    ):
        raise Denied("reviewer access denied")


class ReviewerSessionAccess:
    """Supervisor-owned access boundary using trusted identity and phase inputs."""

    def __init__(self, binding, current_actor, current_phase):
        self.binding = binding
        self.current_actor = current_actor  # Fetch a current, verified principal on every access.
        self.current_phase = current_phase  # Read only from the armed controller.

    def check(self, session, operation, phase):
        authorize(self.binding, self.current_actor(), session=session, operation=operation,
                  phase=phase, current_phase=self.current_phase())
