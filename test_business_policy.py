import copy,json,tempfile,unittest
from pathlib import Path
from business_policy import BUSINESS_RULES,load_rules
from closing_policy import COMMENT_MINIMUM,minimum_opening_payment,opening_payment_enough
from booking_policy import NO_NEXT_LOCATIONS

class PersistentBusinessRulesTests(unittest.TestCase):
 def test_shared_parameters_drive_the_existing_guards(self):
  self.assertEqual(COMMENT_MINIMUM,10000)
  self.assertEqual(NO_NEXT_LOCATIONS,{759379,960963,931882})
  self.assertEqual(minimum_opening_payment(700000),233334)
  self.assertFalse(opening_payment_enough(700000,233333))
  self.assertTrue(opening_payment_enough(700000,233334))
 def test_invalid_financial_parameters_fail_instead_of_silently_defaulting(self):
  for field,value in [('opening_payment_numerator',0),('opening_payment_denominator',0),
                      ('minor_balance_threshold',True),('no_next_locations',[759379,759379])]:
   with self.subTest(field=field),tempfile.TemporaryDirectory() as d:
    data=copy.deepcopy(BUSINESS_RULES);data['parameters'][field]=value
    path=Path(d)/'rules.json';path.write_text(json.dumps(data),encoding='utf-8')
    with self.assertRaises(ValueError):load_rules(path)
