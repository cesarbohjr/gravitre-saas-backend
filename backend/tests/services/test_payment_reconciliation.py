from copy import deepcopy
import unittest
from app.outcome_packs.payment_reconciliation import reconcile_invoice_payments


def fixture():
    invoice = {"Id":"100", "Balance":0, "TotalAmt":100, "CustomerRef":{"value":"customer"},
               "CurrencyRef":{"value":"USD"},"LinkedTxn":[{"TxnType":"Payment","TxnId":"201"},{"TxnType":"Payment","TxnId":"202"}]}
    def pay(rid, day, amount):
        return {"Id":rid,"TxnDate":day,"TotalAmt":amount,"CustomerRef":{"value":"customer"},
                "CurrencyRef":{"value":"USD"},"Line":[{"Amount":amount,"LinkedTxn":[{"TxnType":"Invoice","TxnId":"100"}]}]}
    return invoice, {"queryResponse":{"Payment":[pay("201","2026-12-10",40),pay("202","2026-12-15",60)]}}


class PaymentReconciliationTests(unittest.TestCase):
    def reconcile(self, invoice, payments):
        return reconcile_invoice_payments(invoice, payments, invoice_id="100",action_day="2026-12-12",through_day="2026-12-16")

    def test_verified_split_payment_only_credits_post_action_amount(self):
        invoice, payments = fixture()
        result = self.reconcile(invoice,payments)
        self.assertEqual(result["applied_amount"],100)
        self.assertEqual(result["post_action_amount"],60)
        self.assertFalse(result["bank_settlement_verified"])
        self.assertFalse(result["causal_lift_verified"])

    def test_refuses_missing_or_ambiguous_allocations(self):
        for defect in ("no_links","credit","duplicate_link","missing_payment","replay_duplicate","wrong_customer","wrong_currency",
                       "missing_currency","unapplied","mixed_line","wrong_invoice","future","same_day","historical","void",
                       "total_mismatch","open_balance","zero_invoice","wrong_record","nonfinite"):
            with self.subTest(defect=defect):
                i,p=fixture(); rows=p["queryResponse"]["Payment"]; a,b=rows
                if defect=="no_links": i.pop("LinkedTxn")
                elif defect=="credit": i["LinkedTxn"][0]["TxnType"]="CreditMemo"
                elif defect=="duplicate_link": i["LinkedTxn"].append(deepcopy(i["LinkedTxn"][0]))
                elif defect=="missing_payment": rows.pop()
                elif defect=="replay_duplicate": rows.append(deepcopy(b))
                elif defect=="wrong_customer": b["CustomerRef"]["value"]="other"
                elif defect=="wrong_currency": b["CurrencyRef"]["value"]="CAD"
                elif defect=="missing_currency": b.pop("CurrencyRef")
                elif defect=="unapplied": b["Line"]=[]
                elif defect=="mixed_line": b["Line"][0]["LinkedTxn"].append({"TxnType":"CreditMemo","TxnId":"x"})
                elif defect=="wrong_invoice": b["Line"][0]["LinkedTxn"][0]["TxnId"]="101"
                elif defect=="future": b["TxnDate"]="2026-12-17"
                elif defect=="same_day": b["TxnDate"]="2026-12-12"
                elif defect=="historical": b["TxnDate"]="2026-12-11"
                elif defect=="void": b["Void"]=True
                elif defect=="total_mismatch": b["Line"][0]["Amount"]=59
                elif defect=="open_balance": i["Balance"]=1
                elif defect=="zero_invoice": i["TotalAmt"]=0
                elif defect=="wrong_record": i["Id"]="101"
                elif defect=="nonfinite": b["TotalAmt"]="NaN"
                self.assertIsNone(self.reconcile(i,p))

    def test_payment_allocated_across_multiple_invoices_counts_only_subject(self):
        i,p=fixture()
        b=p["queryResponse"]["Payment"][1];b["TotalAmt"]=90
        b["Line"].append({"Amount":30,"LinkedTxn":[{"TxnType":"Invoice","TxnId":"999"}]})
        self.assertEqual(self.reconcile(i,p)["post_action_amount"],60)

    def test_accounting_adapter_preserves_connector_scope_and_uses_audited_reads(self):
        from dataclasses import dataclass
        from types import ModuleType, SimpleNamespace as NS
        from unittest.mock import patch
        import sys
        from app.services.accounting_payment_evidence import reconcile_scoped_invoice_read

        @dataclass
        class Context:
            connector_id: str
            environment_name: str
        i,p = fixture()
        ctx = Context("qb","staging")
        initial = NS(success=True,connector_id="qb",data={"invoice":i,"payment_reconciliation":{"forged": True}})
        row={"id":"qb","org_id":"org","environment":"staging","type":"quickbooks",
             "config":{"oauth_provider":"quickbooks","realm_id":"123"}}
        repo=ModuleType("app.connectors.repository")
        registry=ModuleType("app.connectors.action_catalog.registry")
        registry.get_action_spec=lambda key:NS(kind="read",requires_approval=False,destructive=False)
        modules={repo.__name__:repo, registry.__name__:registry}
        for arm in ("pass","wrong_connector","wrong_realm","changed_invoice","absent_scope","blocked"):
            with self.subTest(arm=arm):
                calls=[]
                current=ctx if arm!="absent_scope" else Context(None,"staging")
                def get_connector(*args,**kw):
                    copy=deepcopy(row)
                    if arm=="wrong_realm" and calls: copy["config"]["realm_id"]="999"
                    return copy
                repo.get_connector=get_connector
                def invoke(bound,key,args):
                    self.assertEqual(bound.connector_id,"qb")
                    self.assertEqual(args["connector_id"],"qb")
                    calls.append(key)
                    if key=="quickbooks.payments.list":
                        return NS(success=arm!="blocked",connector_id="other" if arm=="wrong_connector" else "qb",data=p)
                    data=deepcopy(i)
                    if arm=="changed_invoice": data["Balance"]=1
                    return NS(success=True,connector_id="qb",data={"invoice":data})
                with patch.dict(sys.modules,modules):
                    got=reconcile_scoped_invoice_read(None,"org",current,initial,"100",
                        {"window_start_date":"2026-12-12","window_end_date":"2026-12-16"},invoke)
                if arm=="pass":
                    self.assertEqual(got["payment_reconciliation"]["post_action_amount"],60)
                    self.assertEqual(calls,["quickbooks.payments.list","quickbooks.invoices.get"])
                else:
                    self.assertNotIn("payment_reconciliation",got)
                    self.assertLessEqual(len(calls),2)


def test_registered_finance_recipe_does_not_treat_zero_balance_as_cash():
    from app.outcome_packs.registry import get_recipe
    from app.services.play_outcome_measurement import evaluate_contribution
    _,recipe=get_recipe("accounting-invoice-collection")
    i,p=fixture()
    proof=reconcile_invoice_payments(i,p,invoice_id="100",action_day="2026-12-12",through_day="2026-12-16")
    for contribution in recipe.contributions:
        assert evaluate_contribution(contribution,{"current":{"invoice":i}}).decision=="undecided"
        decision=evaluate_contribution(contribution,{"current":{"invoice":i,"payment_reconciliation":proof}})
        assert decision.decision=="success"
        if contribution.metric_key=="cash_collected":
            assert decision.value==60 and decision.currency=="USD"
