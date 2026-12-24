"""In-memory server-owned handoff for one isolated synthetic rehearsal."""
from dataclasses import dataclass
from threading import Condition
from time import monotonic
from uuid import UUID
from hashlib import sha256
import re

from reviewer_access import Denied

class OriginalPending(Denied):
    """The authorized next original is not published yet."""


ORDER = (("pre","off"),("pre","on"),("post","off"),("post","on"))

@dataclass(frozen=True)
class Packet:
    phase: str
    arm: str
    raw_digest: str     # The same original digest expected by the pinned controller.
    bundle_digest: str
    payload: bytes

class ReviewExchange:
    def __init__(self, session: UUID, reviewer: UUID, valid_for_s: float):
        if not 0 < valid_for_s <= 1800:
            raise ValueError("bounded witness window required")
        self._session, self._reviewer = session, reviewer
        self._expires = monotonic()+valid_for_s
        self._cv = Condition()
        self._packets, self._opened, self._seen, self._acks = {}, set(), set(), set()
        self._closed = False

    def _live(self):
        if self._closed or monotonic() >= self._expires:
            raise Denied("session unavailable")

    def _gate(self, session, actor):
        self._live()
        if (session,actor)!=(self._session,self._reviewer):
            raise Denied("session unavailable")

    def _active_phase(self):
        return "post" if "pre" in self._acks else "pre"

    def phase(self):
        with self._cv:
            self._live()
            return self._active_phase()

    def close(self):
        with self._cv:
            self._closed=True
            self._packets.clear()
            self._opened.clear()
            self._seen.clear()
            self._cv.notify_all()

    def offer_screened_and_wait(self, *, session, phase, arm, raw_digest, payload):
        """Trusted supervisor only. It must screen the original bytes before offering."""
        key=(phase,arm)
        with self._cv:
            self._live()
            if (session!=self._session or len(self._packets)>=4 or ORDER[len(self._packets)]!=key
                or phase!=self._active_phase() or set(self._packets)!=self._seen
                or not re.fullmatch(r"[0-9a-f]{64}",raw_digest)
                or type(payload) is not bytes or not 0<len(payload)<=262144):
                self.close()
                raise Denied("unexpected evidence sequence")
            packet=Packet(phase,arm,raw_digest,sha256(payload).hexdigest(),payload)
            self._packets[key]=packet
            self._cv.notify_all()
            while key not in self._seen:
                self._live()
                self._cv.wait(max(0,self._expires-monotonic()))
            self._live()
            return packet

    def read_original(self,session,phase,arm,actor,*,wait_s=0):
        with self._cv:
            self._gate(session,actor)
            key=(phase,arm)
            deadline=min(self._expires,monotonic()+min(3,max(0,wait_s)))
            while key not in self._packets:
                index=len(self._packets)
                remaining=deadline-monotonic()
                if (phase!=self._active_phase() or index>=len(ORDER) or ORDER[index]!=key
                    or set(self._packets)!=self._seen):
                    raise Denied("no active original")
                if remaining<=0:
                    if wait_s>0:
                        raise OriginalPending("authorized original pending")
                    raise Denied("no active original")
                self._cv.wait(remaining)
                self._gate(session,actor)
            if phase!=self._active_phase():
                raise Denied("no active original")
            self._opened.add(key)
            return self._packets[key]

    def inspect(self,session,phase,arm,actor,bundle_digest):
        with self._cv:
            self._gate(session,actor)
            key=(phase,arm)
            if (phase!=self._active_phase() or key not in self._opened or key in self._seen
                or bundle_digest!=self._packets[key].bundle_digest):
                raise Denied("inspection not accepted")
            self._seen.add(key)
            self._cv.notify_all()

    def was_inspected(self,phase,arm,bundle_digest):
        with self._cv:
            self._live()
            key=(phase,arm)
            return key in self._seen and self._packets[key].bundle_digest==bundle_digest

    def acknowledge(self,session,phase,actor,ordered_digests):
        with self._cv:
            self._gate(session,actor)
            if phase!=self._active_phase() or phase in self._acks:
                raise Denied("checkpoint not active")
            keys=((phase,"off"),(phase,"on"))
            if any(k not in self._seen for k in keys):
                raise Denied("originals not yet inspected")
            if tuple(ordered_digests)!=tuple(self._packets[k].raw_digest for k in keys):
                raise Denied("does not match ordered decisions")
            self._acks.add(phase)
            self._cv.notify_all()
            return True

    def refuse(self, session, phase, actor):
        """End this session without approving either a write or its acceptance."""
        with self._cv:
            self._gate(session, actor)
            if phase != self._active_phase() or phase in self._acks:
                raise Denied("checkpoint not active")
            self.close()

    def require_complete(self):
        with self._cv:
            self._live()
            if self._acks != {"pre", "post"}:
                raise Denied("both reviewer checkpoints required")

    def await_verified(self,phase,ordered_digests):
        """Return to the supervisor only for the exact accepted pair."""
        with self._cv:
            if phase not in {"pre","post"}:
                raise Denied("checkpoint invalid")
            while phase not in self._acks:
                self._live()
                self._cv.wait(max(0,self._expires-monotonic()))
            self._live()
            if tuple(ordered_digests)!=tuple(self._packets[phase,a].raw_digest for a in ("off","on")):
                self.close()
                raise Denied("checkpoint mismatch")
