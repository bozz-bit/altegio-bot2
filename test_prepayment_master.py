import asyncio
import unittest

from altegio import AltegioError
from visit_checkout import prepayment_master

STAFF = [{'id': 10, 'name': 'Мастона'}, {'id': 11, 'name': 'Рухшона К'}, {'id': 99, 'name': 'Лист Ожидания'},
         {'id': 12, 'name': 'Уволенная', 'fired': 1}]


class FakeAlt:
    location_id = 1270080

    def __init__(self, tx=None, error=None):
        self.tx, self.error = tx, error

    async def _request(self, method, path, **kw):
        if path.startswith('/staff/'):
            return {'data': STAFF}
        if self.error:
            raise AltegioError(self.error)
        return {'data': self.tx}


def run(alt, offer):
    return asyncio.run(prepayment_master(alt, offer, 10))


class PrepaymentMasterTest(unittest.TestCase):
    def test_no_certificate_keeps_visit_master(self):
        self.assertEqual(run(FakeAlt(), {'certificate': None}), 10)

    def test_seller_of_this_branch_gets_the_sale(self):
        self.assertEqual(run(FakeAlt({'id': 5, 'master_id': 11}), {'certificate': {'goods_transaction': 5}}), 11)

    def test_other_branch_goes_to_waiting_list(self):
        alt = FakeAlt(error='Altegio не разрешил доступ. Проверьте ключи и права на выбранный филиал.')
        self.assertEqual(run(alt, {'certificate': {'goods_transaction': 5}}), 99)

    def test_master_not_in_list_goes_to_waiting_list(self):
        self.assertEqual(run(FakeAlt({'id': 5, 'master_id': 12}), {'certificate': {'goods_transaction': 5}}), 99)
        self.assertEqual(run(FakeAlt({'id': 5, 'master_id': 777}), {'certificate': {'goods_transaction': 5}}), 99)

    def test_other_errors_are_not_hidden(self):
        with self.assertRaises(AltegioError):
            run(FakeAlt(error='Altegio вернул ошибку 500.'), {'certificate': {'goods_transaction': 5}})


if __name__ == '__main__':
    unittest.main()
