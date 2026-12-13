# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import UserError


class SaamiWithdrawalWizard(models.TransientModel):
    _name = 'saami.withdrawal.wizard'
    _description = 'Saami Member Capital Withdrawal Wizard'

    member_id = fields.Many2one(
        'saami.member',
        string='Member',
        required=True,
        readonly=True,
    )
    available_capital = fields.Monetary(
        string='Available For-Profit Capital',
        related='member_id.for_profit_capital',
        currency_field='currency_id',
        readonly=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='member_id.currency_id',
        readonly=True,
    )
    amount = fields.Monetary(
        string='Withdrawal Amount',
        currency_field='currency_id',
        required=True,
    )
    date = fields.Date(
        string='Withdrawal Date',
        default=fields.Date.context_today,
        required=True,
    )
    reason = fields.Char(
        string='Reason',
        required=True,
    )

    def action_confirm_withdrawal(self):
        self.ensure_one()
        if self.amount <= 0.0:
            raise UserError(_("Withdrawal amount must be greater than zero."))
        if not self.reason or not self.reason.strip():
            raise UserError(_("A reason is required for capital withdrawals."))

        # Lock cap/capital ledger to prevent concurrent over-withdrawal
        self.env.cr.execute("SELECT pg_advisory_xact_lock(hashtext('saami_for_profit_cap'))")
        self.member_id._recompute_capital_totals()
        if round(self.amount, 2) > round(self.member_id.for_profit_capital, 2):
            raise UserError(_(
                "Withdrawal amount (%(amount).2f) exceeds member's available For-Profit capital (%(avail).2f).",
                amount=self.amount,
                avail=self.member_id.for_profit_capital,
            ))

        self.env['saami.contribution.transaction'].sudo().create({
            'member_id': self.member_id.id,
            'partner_id': self.member_id.partner_id.id if self.member_id.partner_id else False,
            'transaction_type': 'additional_capital',
            'contribution_category': 'for_profit',
            'entry_kind': 'withdrawal',
            'date': self.date,
            'effective_date': self.date,
            'amount': -abs(self.amount),
            'total_charged': -abs(self.amount),
            'currency_id': self.currency_id.id,
            'payment_method': 'withdrawal',
            'reason': self.reason.strip(),
            'state': 'paid',
        })
        return {'type': 'ir.actions.act_window_close'}
