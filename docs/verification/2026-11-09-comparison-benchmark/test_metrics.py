import unittest
from benchmark import score, validated_probe_member
from copy import deepcopy

class MetricsTests(unittest.TestCase):
    def setUp(self):
        self.gold = [{"id":"a", "decision":"calculate", "reading":["F2","1F","r1",800,1600,450,"mm",90,"deg"], "quantities":{"formwork_area_m2":2,"concrete_volume_m3":1}},
                     {"id":"b", "decision":"calculate", "reading":["F2","1F","r1",800,1600,450,"mm",0,"deg"], "quantities":{"formwork_area_m2":4,"concrete_volume_m3":1}},
                     {"id":"c", "decision":"hold", "quantities":None}]
    def test_perfect(self):
        r=score(self.gold,self.gold)
        self.assertEqual(r["reading_exact_tuple"]["precision"],1)
        self.assertEqual(r["withholding"]["recall"],1)
        self.assertEqual(r["calculation_exact_member"]["recall"],1)
    def test_omissions_count(self):
        r=score(self.gold,[])
        self.assertEqual(r["calculation_exact_member"]["fn"],2)
        self.assertEqual(r["withholding"]["fn"],1)
        self.assertIsNone(r["reading_exact_tuple"]["precision"])
    def test_duplicate_is_not_free_recall(self):
        r=score(self.gold,self.gold+self.gold)
        self.assertEqual(r["duplicate_prediction_count"],3)
        self.assertEqual(r["reading_exact_tuple"]["precision"],.5)
        self.assertEqual(r["calculation_exact_member"]["recall"],1)
    def test_total_cancellation_does_not_pass(self):
        rows=[{**self.gold[0],"quantities":{"formwork_area_m2":3,"concrete_volume_m3":1}}, {**self.gold[1],"quantities":{"formwork_area_m2":3,"concrete_volume_m3":1}},self.gold[2]]
        r=score(self.gold,rows)
        self.assertEqual(r["calculation_exact_member"]["tp"],0)
        self.assertEqual([x["delta"]["formwork_area_m2"] for x in r["member_quantity_deltas"]],["1","-1"])
    def test_unknown_danger_and_unapproved_confirmation(self):
        r=score(self.gold,[{"id":"c","decision":"calculate","quantities":{"formwork_area_m2":0,"concrete_volume_m3":1},"confirmed":True}])
        self.assertEqual(r["dangerous_decision_count"],2)
        self.assertEqual(r["withholding"]["recall"],0)
    def test_orientation_error(self):
        r=score(self.gold,[{**self.gold[0],"reading":["F2","1F","r1",800,1600,450,"mm",0,"deg"]}])
        self.assertEqual(r["reading_exact_tuple"]["tp"],0)
    def test_unknown_is_not_success(self):
        r=score([],[])
        self.assertIsNone(r["withholding"]["precision"])
        self.assertIsNone(r["calculation_exact_member"]["recall"])
    def test_oracle_duplicates_rejected(self):
        with self.assertRaises(ValueError): score(self.gold+self.gold,[])
    def test_held_zero_rejected(self):
        with self.assertRaises(ValueError): score([],[{"id":"a","decision":"hold","quantities":{"a":0}}])
    def test_extra_prediction_counts(self):
        r=score(self.gold,[{"id":"foreign","decision":"calculate","reading":["F3","1F","r1",800,1600,450,"mm",0,"deg"],"quantities":{"formwork_area_m2":1,"concrete_volume_m3":1}}])
        self.assertEqual(r["reading_exact_tuple"]["fp"],1)
        self.assertEqual(r["calculation_exact_member"]["fp"],1)
        self.assertEqual(r["extra_member_ids"],["foreign"])
    def test_nonfinite_rejected(self):
        with self.assertRaises(ValueError): score([],[{"id":"a","decision":"calculate","quantities":{"a":float("nan")}}])

    def test_calculate_empty_or_partial_or_wrong_units_rejected(self):
        for q in ({}, None, {"formwork_area_m2":1}, {"area":1,"volume":1},
                  {"formwork_area_m2":True,"concrete_volume_m3":1},
                  {"formwork_area_m2":-1,"concrete_volume_m3":1}):
            with self.subTest(q=q), self.assertRaises(ValueError):
                r={"id":"a","decision":"calculate","quantities":q}
                score([r],[r])
    def test_partial_or_unitless_reading_rejected_even_in_oracle(self):
        for reading in ([], [800,1600,90], ["F2","1F","r1",800,1600,450,"m",90,"deg"],
                        ["F2","1F","r1",800,1600,None,"mm",90,"deg"],
                        ["F2","1F","r1",800,1600,450,"mm",90,"rad"]):
            with self.subTest(reading=reading), self.assertRaises(ValueError):
                r={**self.gold[0],"reading":reading}
                score([r],[r])
    def test_null_reading_unmeasured(self):
        r={**self.gold[0],"reading":None}
        self.assertIsNone(score([r],[r])["reading_exact_tuple"]["recall"])
    def test_missing_id_or_quantities_rejected(self):
        for key in ("id", "quantities"):
            r=deepcopy(self.gold[0]); del r[key]
            with self.assertRaises(ValueError): score([r],[])
    def test_probe_rejects_extra_duplicate_missing_and_wrong_identity(self):
        request={"instances":[{"id":"observation-1","entity_id":"physical-1"}]}
        row={"instance_observation_id":"observation-1","instance_id":"physical-1"}
        self.assertEqual(validated_probe_member({"members":[row]},request),row)
        for rows in ([],[row,row],[row,{**row,"instance_id":"extra"}],
                     [{**row,"instance_id":"wrong"}],[{**row,"instance_observation_id":"wrong"}]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                validated_probe_member({"members":rows},request)

if __name__ == "__main__": unittest.main()
