import unittest
from reconcile import reconcile, digest

class EvidenceTests(unittest.TestCase):
    def reports(self):
        all_ids = ['x', 'y']
        return [dict(checkout='c', tree='t', index=i,total=2,collected=2,collection_hash=digest(all_ids),assigned=[case],executed=1,errors=[],skipped=0,skipped_cases=[],exit=0) for i,case in enumerate(all_ids)]

    def test_exact_clean_inventory_closes_only_backend_gate(self):
        r = reconcile(self.reports(),'c','t',2)
        self.assertTrue(r['backend_gate_passed']); self.assertFalse(r['m1_certified'])

    def test_foreign_pin_never_closes_gate(self):
        a = self.reports(); a[1]['checkout']='old'
        r = reconcile(a,'c','t',2)
        self.assertEqual(r['missing_shards'],[1]); self.assertFalse(r['backend_gate_passed'])

    def test_skip_and_assertion_error_block(self):
        for field in ('skipped_cases','errors'):
            a = self.reports(); a[0][field] = [{'test':'x'}]
            if field == 'skipped_cases': a[0]['skipped']=1
            self.assertFalse(reconcile(a,'c','t',2)['backend_gate_passed'])

    def test_duplicate_or_drift_or_missing_blocks(self):
        a=self.reports(); self.assertFalse(reconcile(a+a[:1],'c','t',2)['backend_gate_passed'])
        a[1]['assigned']=['x']; self.assertFalse(reconcile(a,'c','t',2)['backend_gate_passed'])
        self.assertFalse(reconcile(a[:1],'c','t',2)['backend_gate_passed'])

if __name__ == '__main__': unittest.main()
