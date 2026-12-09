"""Compact AI transport preserves canonical financial facts and plan decisions."""
import copy
import json
import unittest

from pydantic import ValidationError
from openai.lib._parsing._responses import type_to_text_format_param

from parser_instructions import SYSTEM
from parser_wire import CompactReport,compact_report,expand_report
from schemas import Report
from rules import build_plan
from test_rules import SYMBAT,DURDONA,TODAY


class CompactReportTests(unittest.TestCase):
    def test_every_field_roundtrips_and_produces_the_same_plan(self):
        reports=[SYMBAT,DURDONA]
        complete=Report.model_validate(SYMBAT).model_dump()
        complete.update(main_services=[{'name':'Бритьё','price':50000}],promo=True,deposit_used=2000,
            payments=[{'method':'cash','amount':100000},{'method':'transfer','amount':200000}],pledge=500000,pledge_method='cash',
            total=800000,debt=0,prepayment_left=0,membership_purchase=True,membership_topup=True,debt_before=300000,
            membership_type_name='Комплекс 6',membership_total_visits=9,membership_session=3,membership_price=7421400,
            certificate_used=200000,next_service='ЛЭ Комплекс 6',learning_notes=[{'trigger':'проплата',
            'rule':'Абонемент уже полностью оплачен раньше.','evidence':'Проплата означает, что абонемент оплачен раньше.','kind':'terminology'}],
            questions=['Неоднозначное назначение оплаты.'])
        reports.append(complete)
        for report in reports:
            with self.subTest(report=report.get('client')):
                canonical=Report.model_validate(report).model_dump()
                result=expand_report(compact_report(canonical))
                self.assertEqual(result,canonical)
                self.assertEqual(build_plan(result,TODAY),build_plan(canonical,TODAY))

    def test_strict_types_bounds_and_untrusted_extra_fields_are_still_rejected(self):
        cases=[]
        for name,value in (('pay',[{'m':'cash','a':True}]),('pay',[{'m':'cash','a':-1}]),
                           ('pay',[{'m':'cash','a':10**12+1}]),('pay',[{'m':'cash','a':'500'}]),
                           ('flags',['ab','ab']),('flags',['ignore_checks']),('time','25:30'),('date','03.13.2026')):
            cases.append(dict(compact_report(SYMBAT),**{name:value}))
        cases.append(dict(compact_report(SYMBAT),appointment_id=123))
        for case in cases:
            with self.subTest(case=case),self.assertRaises(ValueError):expand_report(case)

    def test_missing_and_explicit_zero_are_distinct(self):
        base=Report.model_validate(SYMBAT).model_dump()
        for field in ('total','debt','debt_before','prepayment_left','certificate_used'):
            with self.subTest(field=field):
                a=copy.deepcopy(base);a[field]=0
                self.assertEqual(expand_report(compact_report(a))[field],0)
                a[field]=None
                self.assertIsNone(expand_report(compact_report(a))[field])

    def test_next_date_without_time_and_partial_next_information_are_preserved(self):
        short=compact_report(SYMBAT)
        short['next']={'date':'27.12','time':None,'service':None}
        result=expand_report(short)
        self.assertEqual(result['next_visit'],{'day':27,'month':12,'year':None,'time':None})
        short['next']={'date':None,'time':'12:00','service':'ЛЭ Комплекс 1'}
        result=expand_report(short)
        self.assertIsNone(result['next_visit'])
        self.assertTrue(result['questions'])
        plan=build_plan(result,TODAY)
        self.assertFalse(plan.questions)
        self.assertEqual(plan.skip_next_reason,'no_next_date')
        self.assertNotIn('create_next',[step.kind for step in plan.steps])

    def test_schema_is_strict_and_smaller_without_removing_local_validation(self):
        old=type_to_text_format_param(Report);new=type_to_text_format_param(CompactReport)
        self.assertTrue(new['strict'])
        for node in [new['schema'],*new['schema'].get('$defs',{}).values()]:
            self.assertFalse(node['additionalProperties'])
            self.assertEqual(set(node['required']),set(node['properties']))
            self.assertNotIn('title',node)
        self.assertLess(len(json.dumps(new)),len(json.dumps(old))*.65)
        self.assertLess(len(SYSTEM),3700)  # Keep the actual transmitted instruction compact (owner rules of 2026-12-09 included).
        self.assertLess(len(json.dumps(compact_report(SYMBAT))),len(json.dumps(Report.model_validate(SYMBAT).model_dump()))*.65)


class MembershipZonesTests(unittest.TestCase):
    def test_zone_list_on_membership_visit_is_not_a_service(self):
        from parser_wire import expand_report
        body=dict(name='Хакимов',time='10:00',date='08.12.2026',services=[dict(n='лицо полностью подмышки и ноги полностью',p=None)],
                  flags=['ab'],pay=[dict(m='cash',a=1687000)],sums=None,ab=dict(name='Комплекс 3',total=7,session=1,price=None,cert=None),
                  next=None,learn=[],ask=[])
        result=expand_report(body)
        self.assertEqual(result['main_services'],[])
        self.assertFalse(any('цену' in q for q in result['questions']))
