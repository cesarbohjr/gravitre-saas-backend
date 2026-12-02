"""Diagnostic-only provenance ledger. No inference from wall time or acoustics."""
from collections import OrderedDict
from dataclasses import dataclass
import hashlib

@dataclass(frozen=True)
class SourceInterval:
    generation: int
    start: int
    end: int

class Ledger:
    def __init__(self, limit=512):
        self.limit = limit
        self.sources = OrderedDict()
        self.packets = OrderedDict()
    def source(self, generation, start, count):
        if generation < 1 or count <= 0 or start < 0:
            raise ValueError("invalid source interval")
        if self.sources and start < next(reversed(self.sources.values())).end:
            raise ValueError("overlapping source interval")
        row = SourceInterval(generation, start, start + count)
        self.sources[start] = row
        if len(self.sources) > self.limit:
            self.sources.popitem(last=False)
        return row
    def provenance(self, start, count):
        if not isinstance(start, int) or count <= 0:
            return None
        cursor, generations = start, set()
        for row in self.sources.values():
            if row.end <= cursor:
                continue
            if row.start > cursor:
                break
            generations.add(row.generation)
            cursor = min(start + count, row.end)
            if cursor == start + count:
                return next(iter(generations)) if len(generations) == 1 else None
        return None
    def packet(self, ssrc, timestamp, sequence, payload, generation):
        key = (ssrc, timestamp & 0xffffffff, sequence & 0xffff)
        row = dict(ssrc=ssrc, timestamp=key[1], sequence=key[2],
                   digest=hashlib.sha256(payload).hexdigest(), generation=generation)
        if key in self.packets and self.packets[key] != row:
            raise ValueError("conflicting RTP identity")
        self.packets[key] = row
        if len(self.packets) > self.limit:
            self.packets.popitem(last=False)
        return row
