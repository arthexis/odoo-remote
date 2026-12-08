"""Read-only catalog inspection using an explicitly allowlisted RPC client."""

class CatalogError(ValueError):
    pass


CATALOG_METHODS = (
    ('product.template', 'fields_get'), ('product.template', 'search_read'),
    ('product.category', 'search_read'), ('uom.uom', 'search_read'),
)


class CatalogReader:
    def __init__(self, client, credentials, *, page_size=100, max_rows=1000):
        if (type(page_size) is not int or not 1 <= page_size <= 200
                or type(max_rows) is not int or not 1 <= max_rows <= 10000):
            raise CatalogError('Invalid catalog bounds')
        self.client, self.credentials = client, credentials
        self.page_size, self.max_rows = page_size, max_rows

    def _call(self, model, method, args, options):
        if (model, method) not in CATALOG_METHODS or (model, method) not in self.client.allowlist:
            raise CatalogError('Catalog operation not allowed')
        user, password = self.credentials(model)
        return self.client.call(user, password, model, method, args, options)

    def _page(self, model, domain, fields, limit):
        rows = self._call(model, 'search_read', [domain],
                          {'fields': list(fields), 'limit': limit, 'order': 'id'})
        if (not isinstance(rows, list) or len(rows) > limit or any(
                not isinstance(row, dict) or type(row.get('id')) is not int or row['id'] <= 0
                or any(field not in row for field in fields) for row in rows)):
            raise CatalogError('Invalid catalog response')
        ids = [row['id'] for row in rows]
        if ids != sorted(set(ids)):
            raise CatalogError('Invalid catalog order')
        return rows

    def _all(self, model, fields):
        result, last = [], 0
        while True:
            limit = min(self.page_size, self.max_rows - len(result) + 1)
            rows = self._page(model, [['id', '>', last]], fields, limit)
            if rows and rows[0]['id'] <= last:
                raise CatalogError('Catalog pagination did not advance')
            if len(result) + len(rows) > self.max_rows:
                raise CatalogError('Catalog exceeds configured bound')
            result.extend(rows)
            if len(rows) < limit:
                return result
            last = rows[-1]['id']

    def product_types(self):
        types = self._call('product.template', 'fields_get', [],
                           {'attributes': ['type', 'selection', 'readonly']})
        if not isinstance(types, dict):
            raise CatalogError('Invalid product type metadata')
        field = 'detailed_type' if 'detailed_type' in types else 'type'
        entry = types.get(field)
        choices = entry.get('selection') if isinstance(entry, dict) else None
        if not isinstance(choices, (list, tuple)) or not choices or any(
                not isinstance(pair, (list, tuple)) or len(pair) != 2
                or not all(isinstance(x, str) and x for x in pair) for pair in choices):
            raise CatalogError('Invalid product type selection')
        if len({pair[0] for pair in choices}) != len(choices):
            raise CatalogError('Duplicate product type selection')
        return field, choices

    def inspect(self):
        field, choices = self.product_types()
        categories = self._all('product.category', ('id', 'name'))
        units = self._all('uom.uom', ('id', 'name', 'category_id', 'uom_type'))
        return field, choices, categories, units

    def find_sku(self, sku):
        if (not isinstance(sku, str) or not sku.strip() or len(sku) > 64
                or any(ord(c) < 32 for c in sku)):
            raise CatalogError('Invalid SKU')
        field, _ = self.product_types()
        rows = self._page('product.template', [['default_code', '=', sku]],
                          ('id', 'name', 'default_code', 'uom_id', field, 'product_variant_id'), 2)
        if len(rows) > 1:
            raise CatalogError('Duplicate catalog internal reference')
        if rows and rows[0]['default_code'] != sku:
            raise CatalogError('Catalog SKU mismatch')
        return rows[0] if rows else None
