# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import UserError


class SaamiProfitPayoutWizard(models.TransientModel):
    _name = 'saami.profit.payout.wizard'
    _description = 'Saami Profit Withdrawal Payment Wizard'

    request_id = fields.Many2one(
        'saami.withdrawal.request',
        string='Withdrawal Request',
        required=True,
        readonly=True,
    )
    member_id = fields.Many2one(
        'saami.member',
        related='request_id.member_id',
        readonly=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        related='request_id.partner_id',
        readonly=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='request_id.currency_id',
        readonly=True,
    )
    amount = fields.Monetary(
        string='Payout Amount',
        currency_field='currency_id',
        related='request_id.amount',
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

    def action_confirm_payout(self):
        self.ensure_one()
        req = self.request_id
        if req.state != 'approved':
            raise UserError(_("Only approved withdrawal requests can be paid."))
        if not self.partner_id:
            raise UserError(_("Member does not have a linked Partner for accounting payment."))

        _equity_acc, payable_acc, _dist_journal = self.env['saami.profit.distribution'].sudo()._get_accounting_config()
        amount = round(float(req.amount), 2)

        payment = self.env['account.payment'].sudo().create({
            'payment_type': 'outbound',
            'partner_type': 'supplier',
            'partner_id': self.partner_id.id,
            'amount': amount,
            'currency_id': self.currency_id.id,
            'journal_id': self.journal_id.id,
            'date': self.payment_date,
            'destination_account_id': payable_acc.id,
            'memo': f"Profit Withdrawal - {req.name} ({req.member_id.name})",
        })
        payment.action_post()

        movement = self.env['saami.profit.movement'].sudo().create({
            'member_id': req.member_id.id,
            'currency_id': self.currency_id.id,
            'date': self.payment_date,
            'movement_type': 'withdrawal',
            'amount': -amount,
            'withdrawal_request_id': req.id,
            'payment_id': payment.id,
            'note': f"Profit Withdrawal {req.name} via {req.payout_method_id.name}",
        })

        req.write({
            'state': 'paid',
            'paid_date': self.payment_date,
            'payment_id': payment.id,
            'movement_id': movement.id,
        })
        req._trigger_email_async('saami.mail_template_withdrawal_paid')
        return {'type': 'ir.actions.act_window_close'}
