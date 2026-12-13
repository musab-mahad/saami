# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import UserError


class SaamiProfitMovement(models.Model):
    _name = 'saami.profit.movement'
    _description = 'Saami Member Profit Account Ledger'
    _order = 'date desc, id desc'

    member_id = fields.Many2one(
        'saami.member',
        string='Member',
        required=True,
        ondelete='cascade',
        index=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Partner',
        related='member_id.partner_id',
        store=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        default=lambda self: self.env.company.currency_id,
        required=True,
    )
    date = fields.Date(
        string='Date',
        default=fields.Date.context_today,
        required=True,
        index=True,
    )
    movement_type = fields.Selection([
        ('allocation', 'Profit Allocation'),
        ('reinvestment', 'Profit Reinvestment'),
        ('withdrawal', 'Profit Withdrawal'),
    ], string='Movement Type', required=True, index=True)
    amount = fields.Monetary(
        string='Amount',
        currency_field='currency_id',
        required=True,
        help="Positive for profit allocations; negative for reinvestments and withdrawals.",
    )
    distribution_id = fields.Many2one(
        'saami.profit.distribution',
        string='Profit Distribution',
        ondelete='restrict',
        index=True,
    )
    withdrawal_request_id = fields.Many2one(
        'saami.withdrawal.request',
        string='Withdrawal Request',
        ondelete='restrict',
    )
    contribution_tx_id = fields.Many2one(
        'saami.contribution.transaction',
        string='Reinvestment Ledger Line',
        ondelete='restrict',
    )
    move_id = fields.Many2one(
        'account.move',
        string='Journal Entry',
        ondelete='restrict',
    )
    payment_id = fields.Many2one(
        'account.payment',
        string='Payment',
        ondelete='restrict',
    )
    note = fields.Char(string='Notes')

    def _auto_init(self):
        res = super()._auto_init()
        self.env.cr.execute("""
            CREATE INDEX IF NOT EXISTS idx_saami_profit_movement_member_type
            ON saami_profit_movement (member_id, movement_type);
        """)
        return res

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        members = records.mapped('member_id')
        if members:
            members._recompute_profit_totals()
        return records

    def write(self, vals):
        raise UserError(_("Profit account ledger movements are immutable and cannot be modified."))

    def unlink(self):
        raise UserError(_("Profit account ledger movements are immutable and cannot be deleted."))
