#!/usr/bin/env bash
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true ]]
network="transport-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
db="$network-db"
app="$network-app"
cleanup() { docker rm -f "$app" "$db" >/dev/null 2>&1 || true; docker network rm "$network" >/dev/null 2>&1 || true; }
trap cleanup EXIT
docker pull postgres:15-alpine
docker pull odoo:16.0
docker network create --internal "$network"
docker run -d --name "$db" --network "$network" --network-alias db \
  -e POSTGRES_USER=odoo -e POSTGRES_PASSWORD=disposable_ci_only -e POSTGRES_DB=postgres postgres:15-alpine
for attempt in $(seq 1 120); do
  if docker exec "$db" pg_isready -h 127.0.0.1 -U odoo -d postgres >/dev/null 2>&1; then break; fi
  sleep 1
done
docker exec "$db" pg_isready -h 127.0.0.1 -U odoo -d postgres || { docker logs "$db"; exit 1; }
common=(--network "$network" -e HOST=db -e USER=odoo -e PASSWORD=disposable_ci_only)
opts=(-d transport_ci --db_host=db --db_user=odoo --db_password=disposable_ci_only --max-cron-threads=0)
docker run --rm "${common[@]}" odoo:16.0 odoo "${opts[@]}" -i crm,product,sale_management --without-demo=all --stop-after-init --no-http
docker run --rm -i "${common[@]}" odoo:16.0 odoo shell "${opts[@]}" --no-http <<'PY'
assert env.cr.dbname == 'transport_ci'
env.ref('base.user_admin').write({'password': 'synthetic-admin-only'})
env['res.users'].create({'name':'Synthetic limited user','login':'fixture-limited','password':'synthetic-limited-only','groups_id':[(6,0,[env.ref('base.group_user').id])]})
env['crm.lead'].create({'name':'Synthetic transport opportunity','type':'opportunity'})
category = env['product.category'].create({'name':'Synthetic catalog category'})
for name, sku in [('Synthetic product','SYNTH-UNIQUE'), ('Synthetic duplicate 1','SYNTH-DUP'), ('Synthetic duplicate 2','SYNTH-DUP')]:
    env['product.template'].create({'name':name,'default_code':sku,'categ_id':category.id,'detailed_type':'consu'})
partner = env['res.partner'].create({'name':'Synthetic discovery customer'})
template = env['sale.order.template'].create({'name':'Synthetic discovery template'})
product = env['product.template'].search([('default_code','=','SYNTH-UNIQUE')]).product_variant_id
env.company.partner_id.country_id = env.ref('base.us')
env.company.account_fiscal_country_id = env.ref('base.us')
pricelist = env['product.pricelist'].create({'name':'Synthetic discovery prices',
    'currency_id':env.company.currency_id.id})
order = env['sale.order'].create({'partner_id':partner.id,'pricelist_id':pricelist.id,
    'sale_order_template_id':template.id,'client_order_ref':'DISCOVERY-REF',
    'order_line':[(0,0,{'name':'Synthetic discovery line','product_id':product.id,
        'product_uom':product.uom_id.id,'product_uom_qty':1,'price_unit':12,'tax_id':[(6,0,[])]})]})
env['sale.order'].create({'partner_id':partner.id,'pricelist_id':pricelist.id,
    'client_order_ref':'DISCOVERY-SECOND'})
env.cr.commit()
print('TRANSPORT_FIXTURE_OK')
PY
docker run --rm -i "${common[@]}" -e PYTHONPATH=/source -v "$GITHUB_WORKSPACE:/source:ro" \
  odoo:16.0 odoo shell "${opts[@]}" --no-http < tools/check_quotation_orm.py | tee /tmp/quotation-acceptance.log
grep -Fx ODOO_QUOTATION_PLAN_VERIFY_OK /tmp/quotation-acceptance.log
docker run -d --name "$app" --network-alias app "${common[@]}" odoo:16.0 odoo "${opts[@]}" --http-interface=0.0.0.0 --db-filter='^transport_ci$' --no-database-list
docker run --rm --user 0 --network "$network" -e PYTHONPATH=/source -v "$GITHUB_WORKSPACE:/source:ro" \
  --entrypoint python3 odoo:16.0 /source/tools/check_real_transport.py
