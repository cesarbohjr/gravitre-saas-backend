"""Connect a manual QA reviewer to the exact native producer's exchange."""
import httpx

from acceptance_auth import AcceptanceIdentity
from manual_witness import serve_private_witness
from review_exchange import ReviewExchange


def run_manual_session(*, binding, auth_reads, directory, produce, timeout=300):
    """Run a synthetic producer once, while the external reviewer drives the gates.

    The identity reader is the existing scoped Acceptance relay. No bearer
    is accepted at startup: reviewers present their own on each request.
    The producer receives just the server-owned exchange, not a client or token.
    """
    exchange = ReviewExchange(binding.session, binding.reviewer, timeout)
    identity = AcceptanceIdentity(binding, "sb_publishable_relay", auth_reads.membership,
                                  transport=httpx.MockTransport(auth_reads.transport))
    try:
        with serve_private_witness(identity, exchange, directory):
            result = produce(exchange)
            exchange.require_complete()
            return result
    finally:
        identity.close()
