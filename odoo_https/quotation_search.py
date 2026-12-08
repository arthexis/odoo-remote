"""Read-only quotation discovery using native Odoo search domains."""
from .domain import search_read

QUOTATION_SEARCH_METHODS = (('sale.order', 'search_read'),)
RESULT_FIELDS = ('id', 'name', 'partner_id', 'state', 'date_order',
                 'currency_id', 'amount_total', 'client_order_ref')
TEXT_FIELDS = ('name', 'partner_id.name', 'client_order_ref', 'order_line.name')


def quotation_domain(*, query=None, folio=None, customer=None,
                     template_id=None, product_id=None):
    """Combine explicit filters with AND; free text matches any text field."""
    domain = []
    for value in (query, folio, customer):
        if value is not None and (not isinstance(value, str)
                                  or not value.strip() or len(value) > 120):
            raise ValueError('Invalid quotation search text')
    for value in (template_id, product_id):
        if value is not None and (type(value) is not int or not 0 < value <= 2147483647):
            raise ValueError('Invalid quotation search ID')
    if folio is not None:
        domain.append(['name', '=', folio.strip()])
    if customer is not None:
        domain.append(['partner_id.name', 'ilike', customer.strip()])
    if template_id is not None:
        domain.append(['sale_order_template_id', '=', template_id])
    if product_id is not None:
        domain.append(['order_line.product_id', '=', product_id])
    if query is not None:
        domain.extend(['|'] * (len(TEXT_FIELDS) - 1))
        domain.extend([[field, 'ilike', query.strip()] for field in TEXT_FIELDS])
    if not domain:
        raise ValueError('At least one quotation filter is required')
    return domain


class QuotationReader:
    """Caller provides credentials and allowlist; Odoo enforces access."""
    def __init__(self, client, credentials):
        self.client, self.credentials = client, credentials

    def search(self, *, query=None, folio=None, customer=None,
               template_id=None, product_id=None, limit=50, offset=0):
        domain = quotation_domain(query=query, folio=folio, customer=customer,
                                  template_id=template_id, product_id=product_id)
        return search_read(self.client, self.credentials, 'sale.order', domain,
                           list(RESULT_FIELDS), limit, offset,
                           order='date_order desc, id desc')
