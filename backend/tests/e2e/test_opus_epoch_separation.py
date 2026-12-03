import unittest

from opus_epoch_separation import Codec, arm


class EpochSeparationTest(unittest.TestCase):
    def test_matched_decode_excludes_retired_state_without_increasing_loss_span(self):
        codec = Codec()
        old = codec.encode(1100, 15, 0)
        new = codec.encode(1700, 24, 0)
        for lost in [None, 5]:
            with self.subTest(lost=lost):
                control = arm(codec, old, new, isolated=False, lost=lost)
                candidate = arm(codec, old, new, isolated=True, lost=lost)
                rejects = ["wrong_epoch", "unbound_payload", "duplicate_or_late"]
                if lost is not None:
                    rejects.append("duplicate_or_late")
                for row in (control, candidate):
                    self.assertEqual(row["rejected"], rejects)
                    self.assertEqual(row["decoder_invocations"], 39 - int(lost is not None))
                    self.assertEqual(row["second_tone_gap_ms"], 0 if lost is None else 20)
                self.assertEqual(candidate["neutral_mismatched_packets"], 0)
                self.assertGreater(control["neutral_mismatched_packets"], 0)


if __name__ == "__main__":
    unittest.main()
