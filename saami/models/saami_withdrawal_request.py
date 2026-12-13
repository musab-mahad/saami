# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import UserError


class SaamiWithdrawalRequest(models.Model):
    _name = 'saami.withdrawal.request'
    _description = 'Saami Profit Withdrawal Request'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'request_date desc, id desc'

    name = fields.Char(
        string='Request Reference',
        readonly=True,
        copy=False,
        default=lambda self: _('New'),
    )
    member_id = fields.Many2one(
        'saami.member',
        string='Member',
        required=True,
        ondelete='cascade',
        index=True,
        tracking=True,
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
        related='member_id.currency_id',
        store=True,
    )
    request_date = fields.Date(
        string='Request Date',
        default=fields.Date.context_today,
        required=True,
        tracking=True,
    )
    amount = fields.Monetary(
        string='Requested Amount',
        currency_field='currency_id',
        required=True,
        tracking=True,
    )
    payout_method_id = fields.Many2one(
        'saami.payout.method',
        string='Payout Method',
        required=True,
        domain="[('is_active', '=', True)]",
        ondelete='restrict',
        tracking=True,
    )
    account_holder = fields.Char(
        string='Account Holder',
        required=True,
        tracking=True,
        help="Legal name on the payout account.",
    )
    account_number = fields.Char(
        string='Account / Phone Number',
        required=True,
        tracking=True,
        help="Account number or mobile wallet phone number.",
    )
    note = fields.Text(string='Member Note')
    state = fields.Selection([
        ('pending', 'Pending Review'),
        ('approved', 'Approved'),
        ('paid', 'Paid'),
        ('rejected', 'Rejected'),
        ('cancelled', 'Cancelled'),
    ], string='Status', default='pending', required=True, readonly=True, index=True, tracking=True)
    rejection_reason = fields.Text(string='Rejection Reason', readonly=True, tracking=True)
    approved_by = fields.Many2one('res.users', string='Approved By', readonly=True, copy=False)
    approved_date = fields.Datetime(string='Approved Date', readonly=True, copy=False)
    paid_date = fields.Date(string='Paid Date', readonly=True, copy=False)
    payment_id = fields.Many2one('account.payment', string='Accounting Payment', readonly=True, copy=False)
    movement_id = fields.Many2one('saami.profit.movement', string='Profit Ledger Movement', readonly=True, copy=False)

    _sql_constraints = [
        ('uniq_withdrawal_req_ref', 'unique(name)', 'Withdrawal Request Reference must be unique!'),
    ]

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('saami.withdrawal.request') or _('New')
        return super().create(vals_list)

    def _send_withdrawal_email(self, template_xmlid):
        self = self.sudo()
        template = self.env.ref(template_xmlid, raise_if_not_found=False)
        if not template:
            return
        for rec in self:
            if rec.member_id and (rec.member_id.email or (rec.partner_id and rec.partner_id.email)):
                template.send_mail(rec.id, force_send=True)

    def _trigger_email_async(self, template_xmlid):
        for rec in self:
            if hasattr(rec, 'with_delay'):
                rec.sudo().with_delay()._send_withdrawal_email(template_xmlid)
            else:
                rec.sudo()._send_withdrawal_email(template_xmlid)

    @api.model
    def _get_available_profit_balance(self, member, lock=False):
        """Return (profit_balance, reserved_amount, available_amount) for withdrawal/reinvestment."""
        if lock:
            self.env.cr.execute("SELECT pg_advisory_xact_lock(hashtext('saami_profit_balance_' || %s))", (str(member.id),))
        self.env.flush_all()
        member._recompute_profit_totals()
        self.env.cr.execute("""
            SELECT COALESCE(SUM(amount), 0.0)
            FROM saami_withdrawal_request
            WHERE member_id = %s AND state IN ('pending', 'approved')
        """, (member.id,))
        reserved = float(self.env.cr.fetchone()[0] or 0.0)
        balance = float(member.profit_balance or 0.0)
        available = max(0.0, round(balance - reserved, 2))
        return round(balance, 2), round(reserved, 2), available

    def action_approve(self):
        for rec in self:
            if rec.state != 'pending':
                raise UserError(_("Only pending withdrawal requests can be approved."))
            rec.write({
                'state': 'approved',
                'approved_by': self.env.uid,
                'approved_date': fields.Datetime.now(),
            })
            rec._trigger_email_async('saami.mail_template_withdrawal_approved')
        return True

    def action_open_pay_wizard(self):
        self.ensure_one()
        if self.state != 'approved':
            raise UserError(_("Only approved withdrawal requests can be paid."))
        return {
            'name': _('Pay Profit Withdrawal'),
            'type': 'ir.actions.act_window',
            'res_model': 'saami.profit.payout.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_request_id': self.id},
        }

    def action_open_reject_wizard(self):
        self.ensure_one()
        if self.state not in ('pending', 'approved'):
            raise UserError(_("Only pending or approved withdrawal requests can be rejected."))
        return {
            'name': _('Reject Withdrawal Request'),
            'type': 'ir.actions.act_window',
            'res_model': 'saami.withdrawal.reject.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_request_id': self.id},
        }

    def action_cancel(self):
        for rec in self:
            if rec.state != 'pending':
                raise UserError(_("Only pending withdrawal requests can be cancelled."))
            rec.write({'state': 'cancelled'})
        return True
