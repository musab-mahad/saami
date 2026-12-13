# -*- coding: utf-8 -*-
from odoo import models, fields


class SaamiPayoutMethod(models.Model):
    _name = 'saami.payout.method'
    _description = 'Saami Profit Payout Method'
    _order = 'sequence, id'

    sequence = fields.Integer(string='Sequence', default=10)
    name = fields.Char(string='Name', required=True)
    code = fields.Char(string='Code', required=True)
    method_type = fields.Selection([
        ('mobile_money', 'Mobile Money'),
        ('bank', 'Bank Transfer'),
        ('cash', 'Cash'),
    ], string='Type', required=True, default='mobile_money')
    is_active = fields.Boolean(string='Active', default=True)
    notes = fields.Char(string='Instructions / Notes')

    _sql_constraints = [
        ('uniq_payout_method_code', 'unique(code)', 'Payout Method code must be unique!'),
    ]
