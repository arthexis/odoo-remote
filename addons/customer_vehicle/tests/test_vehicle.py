from psycopg2.errors import UniqueViolation
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class CustomerVehicleTest(TransactionCase):
    def setUp(self):
        super().setUp()
        self.vehicles = self.env['customer.vehicle']
        self.company = self.env.company
        self.partner = self.env['res.partner'].create({'name':'Synthetic customer'})
        self.vals = dict(partner_id=self.partner.id, company_id=self.company.id,
                         brand='Example', model='One', model_year=2024,
                         vin='1ABCDEFGH23456789')
        self.other = self.env['res.company'].create({'name':'Synthetic other company'})

    def user(self, group, login):
        return self.env['res.users'].create({
            'name':login, 'login':login, 'company_id':self.company.id,
            'company_ids':[(6,0,[self.company.id])],
            'groups_id':[(6,0,[self.env.ref('customer_vehicle.'+group).id])],
        })

    def test_normal_create_write_archive(self):
        vehicle = self.vehicles.create(dict(self.vals,vin=' 1abcdefgh23456789 '))
        self.assertEqual(vehicle.vin,self.vals['vin'])
        self.assertEqual(vehicle.name,'Example One 2024')
        vehicle.write({'model':'Two'})
        self.assertEqual(vehicle.name,'Example Two 2024')
        vehicle.action_archive()
        self.assertFalse(self.vehicles.search([('id','=',vehicle.id)]))
        self.assertEqual(self.vehicles.with_context(active_test=False).search(
            [('id','=',vehicle.id)]),vehicle)
        vehicle.action_unarchive()
        self.assertTrue(vehicle.active)

    def test_invalid_fields(self):
        for patch in ({'vin':'bad'}, {'vin':'1IBCDEFGH23456789'},
                      {'vin':'1ABCDEFGH234567890'}, {'brand':'  '},
                      {'model_year':1885}):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.vehicles.create(dict(self.vals,**patch))

    def test_database_unique_even_archived(self):
        vehicle = self.vehicles.create(self.vals)
        vehicle.action_archive()
        with self.assertRaises(UniqueViolation), self.env.cr.savepoint():
            self.vehicles.create(dict(self.vals,vin=self.vals['vin'].lower()))
            self.env.flush_all()
        self.assertEqual(self.vehicles.with_context(active_test=False).search_count(
            [('vin','=',vehicle.vin)]),1)

    def test_company_consistency(self):
        partner = self.env['res.partner'].create({
            'name':'Other company customer','company_id':self.other.id})
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.vehicles.create(dict(self.vals,partner_id=partner.id))

    def test_native_permissions(self):
        reader = self.user('group_vehicle_user','vehicle-reader')
        manager = self.user('group_vehicle_manager','vehicle-manager')
        vehicle = self.vehicles.with_user(manager).create(self.vals)
        self.assertEqual(vehicle.with_user(reader).vin,self.vals['vin'])
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            vehicle.with_user(reader).write({'model':'Denied'})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.vehicles.with_user(reader).create(dict(self.vals,vin='2ABCDEFGH23456789'))
        vehicle.with_user(manager).write({'model':'Allowed'})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            vehicle.with_user(manager).unlink()
        hidden = self.vehicles.create(dict(self.vals,company_id=self.other.id,
                                          vin='3ABCDEFGH23456789'))
        self.assertFalse(self.vehicles.with_user(manager).search([('id','=',hidden.id)]))
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            hidden.with_user(manager).write({'model':'Denied'})
