# -*- coding: utf-8 -*-
from odoo import models, fields, _
from odoo.exceptions import UserError


class SaamiWithdrawalRejectWizard(models.TransientModel):
    _name = 'saami.withdrawal.reject.wizard'
    _description = 'Saami Reject Withdrawal Request Wizard'

    request_id = fields.Many2one(
        'saami.withdrawal.request',
        string='Withdrawal Request',
        required=True,
        readonly=True,
    )
    rejection_reason = fields.Text(
        string='Rejection Reason',
        required=True,
    )

    def action_confirm_reject(self):
        self.ensure_one()
        if not self.rejection_reason or not self.rejection_reason.strip():
            raise UserError(_("Please provide a rejection reason."))
        req = self.request_id
        if req.state not in ('pending', 'approved'):
            raise UserError(_("Only pending or approved withdrawal requests can be rejected."))
        req.write({
            'state': 'rejected',
            'rejection_reason': self.rejection_reason.strip(),
        })
        req._trigger_email_async('saami.mail_template_withdrawal_rejected')
        return {'type': 'ir.actions.act_window_close'}
