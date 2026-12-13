# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import UserError


class SaamiProfitPayoutWizard(models.TransientModel):
    _name = 'saami.profit.payout.wizard'
    _description = 'Saami Member Profit Payout Wizard'

    line_id = fields.Many2one(
        'saami.profit.distribution.line',
        string='Profit Line',
        required=True,
        readonly=True,
    )
    member_id = fields.Many2one(
        'saami.member',
        related='line_id.member_id',
        readonly=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        related='line_id.partner_id',
        readonly=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='line_id.currency_id',
        readonly=True,
    )
    amount = fields.Monetary(
        string='Payout Amount',
        currency_field='currency_id',
        required=True,
        readonly=True,
    )
    journal_id = fields.Many2one(
        'account.journal',
        string='Payment Journal',
        domain="[('type', 'in', ('bank', 'cash'))]",
        required=True,
    )
    payment_date = fields.Date(
        string='Payment Date',
        default=fields.Date.context_today,
        required=True,
    )

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if res.get('line_id'):
            line = self.env['saami.profit.distribution.line'].browse(res['line_id'])
            if line.exists():
                res['amount'] = line.remaining_amount
        return res

    def action_confirm_payout(self):
        self.ensure_one()
        line = self.line_id
        if line.distribution_id.state != 'allocated':
            raise UserError(_("Profit can only be paid out after the distribution is Allocated & Posted."))
        if line.payout_state != 'unpaid' or line.remaining_amount <= 0.0:
            raise UserError(_("This profit line has no unpaid balance remaining."))
        if not self.partner_id:
            raise UserError(_("Member does not have a linked Partner for accounting payment."))

        _equity_acc, payable_acc, _dist_journal = line.distribution_id._get_accounting_config()
        amount = round(float(line.remaining_amount), 2)

        payment = self.env['account.payment'].sudo().create({
            'payment_type': 'outbound',
            'partner_type': 'supplier',
            'partner_id': self.partner_id.id,
            'amount': amount,
            'currency_id': self.currency_id.id,
            'journal_id': self.journal_id.id,
            'date': self.payment_date,
            'destination_account_id': payable_acc.id,
            'memo': f"Profit Payout - {line.distribution_id.name} ({line.member_id.name})",
        })
        payment.action_post()

        line.write({
            'paid_amount': line.allocated_profit,
            'payout_state': 'paid',
            'payment_id': payment.id,
        })
        line.member_id._recompute_profit_totals()
        return {'type': 'ir.actions.act_window_close'}
