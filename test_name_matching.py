import unittest
from dataclasses import replace
from unittest.mock import AsyncMock,patch

from altegio import Altegio,AltegioError
from test_altegio import appointment
from test_rules import SYMBAT,TODAY
from visit_flow import bind_report,match_report


class NameMatchingTests(unittest.IsolatedAsyncioTestCase):
    async def match(self,rows,**changes):
        parsed=dict(SYMBAT,client='Гулхайо',**changes)
        with patch.object(Altegio,'list_confirmed_appointments',new=AsyncMock(return_value=rows)):
            result=await match_report(parsed,Altegio(1309808),TODAY)
        return result,parsed

    def row(self,**changes):
        return replace(appointment(),client_name='Гульхайо',starts_at=f'{TODAY}T09:00:00',**changes)

    async def test_soft_sign_variant_with_matching_time_is_bound_to_canonical_client(self):
        row,parsed=await self.match([self.row()])
        bound=bind_report(parsed,row)
        self.assertEqual(bound['client'],'Гульхайо')
        self.assertFalse(bound['questions'])

    async def test_matching_service_can_corroborate_without_time(self):
        row=self.row()
        row,parsed=await self.match([row],time=None,main_services=[{'name':row.services[0]['name'],'price':100000}])
        self.assertEqual(bind_report(parsed,row)['time'],'09:00')

    async def test_similar_name_alone_or_conflicting_time_does_not_match(self):
        for changes in ({'time':None},{'time':'10:00'}):
            with self.subTest(changes=changes),self.assertRaises(AltegioError):
                await self.match([self.row()],**changes)

    async def test_two_similar_candidates_remain_ambiguous(self):
        with self.assertRaises(AltegioError):
            await self.match([self.row(),replace(self.row(),id=11,team_member_id=31)])

    async def test_service_disambiguates_two_similar_names(self):
        first=self.row()
        second=replace(first,id=11,services=[{'id':41,'name':'ЛЭ Комплекс 2','price':100000}])
        result,_=await self.match([first,second],membership_type_name='Комплекс 2')
        self.assertEqual(result.id,11)

    async def test_single_letter_typo_with_exact_time_and_short_distinct_names(self):
        with patch.object(Altegio,'list_confirmed_appointments',new=AsyncMock(return_value=[replace(self.row(),client_name='Макпал')])):
            found=await match_report(dict(SYMBAT,client='Макпад'),Altegio(1309808),TODAY)
            self.assertEqual(found.client_name,'Макпал')
        with patch.object(Altegio,'list_confirmed_appointments',new=AsyncMock(return_value=[replace(self.row(),client_name='Алина')])):
            with self.assertRaises(AltegioError):
                await match_report(dict(SYMBAT,client='Алия'),Altegio(1309808),TODAY)

    async def test_price_disagreement_is_preserved_for_financial_validation(self):
        row,parsed=await self.match([self.row()],main_services=[{'name':'Другая услуга','price':1}])
        bound=bind_report(parsed,row)
        self.assertEqual(bound['main_services'],[{'name':'Другая услуга','price':1}])

    async def test_kazakh_spelling_needs_the_same_corroboration(self):
        row=replace(self.row(),client_name='Нұргүл')
        with patch.object(Altegio,'list_confirmed_appointments',new=AsyncMock(return_value=[row])):
            found=await match_report(dict(SYMBAT,client='Нургуль'),Altegio(1309808),TODAY)
            self.assertEqual(bind_report(dict(SYMBAT,client='Нургуль'),found)['client'],'Нұргүл')
            with self.assertRaises(AltegioError):
                await match_report(dict(SYMBAT,client='Нургуль',time=None),Altegio(1309808),TODAY)

    async def test_common_cyrillic_spelling_variants_need_matching_time(self):
        for written,actual in (('Ойша','Оиша'),('Гулхаë','Гулхайо')):
            with self.subTest(written=written),patch.object(Altegio,'list_confirmed_appointments',new=AsyncMock(return_value=[replace(self.row(),client_name=actual)])):
                found=await match_report(dict(SYMBAT,client=written),Altegio(1309808),TODAY)
                self.assertEqual(bind_report(dict(SYMBAT,client=written),found)['client'],actual)


class SpellingVariantTests(unittest.TestCase):
    def test_e_variants_and_latin_spelling_normalize_to_one_name(self):
        from name_matching import normalized_name
        self.assertEqual(normalized_name('Эзоз'),normalized_name('Езоз'))
        self.assertEqual(normalized_name('Durdonabonu'),normalized_name('Дурдонабону'))
        self.assertEqual(normalized_name('Shahzoda'),normalized_name('Шахзода'))
        self.assertEqual(normalized_name("Go'zal"),normalized_name('Гузал'))
        self.assertNotEqual(normalized_name('Алия'),normalized_name('Алина'))
