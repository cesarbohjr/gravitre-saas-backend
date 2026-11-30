import unittest
from tests.e2e.rtp_provenance_ledger import Ledger
class LedgerTests(unittest.TestCase):
    def test_generation_boundaries(self):
        l=Ledger();l.source(1,0,960);l.source(2,960,960)
        self.assertEqual(l.provenance(0,960),1)
        self.assertEqual(l.provenance(960,960),2)
        self.assertIsNone(l.provenance(480,960))
        self.assertIsNone(l.provenance(1920,960))
    def test_wrap_and_ssrc(self):
        l=Ledger();a=l.packet(1,0xffffffff,65535,b'a',1);b=l.packet(1,0x100000000,65536,b'b',2);c=l.packet(2,0,0,b'b',2)
        self.assertEqual(b['timestamp'],0);self.assertEqual(b['sequence'],0)
        self.assertNotEqual(b,c);self.assertEqual(len(l.packets),3)
    def test_duplicate_conflict(self):
        l=Ledger();l.packet(1,1,1,b'a',1);l.packet(1,1,1,b'a',1)
        with self.assertRaises(ValueError):l.packet(1,1,1,b'b',2)
    def test_bounded_and_unknown(self):
        l=Ledger(2)
        for i in range(3):l.source(1,i*960,960);l.packet(1,i,i,b'a',None)
        self.assertEqual(len(l.sources),2);self.assertEqual(len(l.packets),2);self.assertIsNone(l.provenance(0,960))
