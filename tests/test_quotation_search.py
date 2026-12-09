import unittest
from unittest.mock import Mock
from odoo_https.client import TransportError
from odoo_https.quotation_search import (
    QUOTATION_SEARCH_METHODS, RESULT_FIELDS, QuotationReader, quotation_domain,
)


class QuotationSearchTest(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.allowlist = set(QUOTATION_SEARCH_METHODS)
        self.credentials = Mock(return_value=('fixture','password'))
        self.reader = QuotationReader(self.client, self.credentials)

    def test_filters(self):
        self.assertEqual(quotation_domain(folio=' S001 ', customer='Acme',
                         template_id=5, product_id=9), [
            ['name','=','S001'], ['partner_id.name','ilike','Acme'],
            ['sale_order_template_id','=',5], ['order_line.product_id','=',9]])

    def test_free_text_and_filters(self):
        self.assertEqual(quotation_domain(query='Part', customer='Acme'), [
            ['partner_id.name','ilike','Acme'], '|','|','|',
            ['name','ilike','Part'], ['partner_id.name','ilike','Part'],
            ['client_order_ref','ilike','Part'], ['order_line.name','ilike','Part']])

    def test_native_call(self):
        rows = [{'id':42,'name':'S001','currency_id':[1,'USD']}]
        self.client.call.return_value = rows
        self.assertIs(self.reader.search(query='Part',limit=8,offset=4),rows)
        self.credentials.assert_called_once_with('sale.order')
        self.client.call.assert_called_once_with('fixture','password','sale.order',
            'search_read',[quotation_domain(query='Part')],
            {'fields':list(RESULT_FIELDS),'limit':8,'offset':4,
             'order':'date_order desc, id desc'})

    def test_invalid_inputs(self):
        for kwargs in ({}, {'query':' '}, {'query':'x'*121}, {'folio':8},
                       {'template_id':True}, {'product_id':0}, {'product_id':2**31},
                       {'query':'test','limit':0}, {'query':'test','offset':-1}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.reader.search(**kwargs)
        self.client.call.assert_not_called()

    def test_caller_allowlist(self):
        self.client.allowlist = set()
        with self.assertRaises(TransportError):
            self.reader.search(query='Part')
        self.credentials.assert_not_called()
        self.client.call.assert_not_called()

    def test_native_error_propagates(self):
        self.client.call.side_effect = TransportError('Denied','access_denied')
        with self.assertRaises(TransportError) as exc:
            self.reader.search(query='Part')
        self.assertEqual(exc.exception.code,'access_denied')
        self.client.call.assert_called_once()
