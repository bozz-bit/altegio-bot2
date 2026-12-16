import unittest

from altegio import AltegioError
from financial_context import membership_transaction


class FakeAlt:
    home = 1344725  # Чиланзар sold the membership.

    def __init__(self, location_id):
        self.location_id = location_id

    async def _request(self, method, path):
        if self.location_id != self.home:
            raise AltegioError('Altegio не разрешил доступ. Проверьте ключи и права на выбранный филиал.')
        return {'data': {'id': 650088889, 'document_id': 748809727}}


class CrossBranchMembershipTests(unittest.IsolatedAsyncioTestCase):
    async def test_same_branch_reads_the_transaction(self):
        self.assertEqual((await membership_transaction(FakeAlt(1344725), 650088889))['id'], 650088889)

    async def test_other_branch_names_where_the_membership_was_sold(self):
        with self.assertRaises(AltegioError) as caught:
            await membership_transaction(FakeAlt(1313023), 650088889)
        self.assertIn('Чиланзар', str(caught.exception))
        self.assertNotIn('ключи', str(caught.exception))

    async def test_other_errors_are_not_hidden(self):
        class Broken(FakeAlt):
            async def _request(self, method, path):
                raise AltegioError('Altegio вернул ошибку 500.')
        with self.assertRaises(AltegioError) as caught:
            await membership_transaction(Broken(1313023), 1)
        self.assertIn('500', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
