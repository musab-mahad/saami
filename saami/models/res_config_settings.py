# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import ValidationError
import secrets


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    saami_jwt_secret = fields.Char(
        string='Saami JWT Secret',
        config_parameter='saami.jwt_secret',
        help="Secret key used to sign and verify JSON Web Tokens for Saami APIs.",
    )
    saami_jwt_expiration_hours = fields.Integer(
        string='JWT Expiration (Hours)',
        default=168,
        config_parameter='saami.jwt_expiration_hours',
        help="Validity duration of issued access tokens in hours (168 hours = 7 days).",
    )
    saami_google_client_id = fields.Char(
        string='Google Client ID(s)',
        config_parameter='saami.google_client_id',
        help="Google OAuth Client ID(s) from Google Cloud Console. Multiple IDs (Web, Android, iOS) can be comma-separated.",
    )

    # Ownership Cap Policy
    saami_cap_fixed_amount = fields.Float(
        string='Placeholder Cooperative Capital (For-Profit)',
        config_parameter='saami.cap_fixed_amount',
        help="Baseline/placeholder total For-Profit capital for the cooperative. "
             "While actual For-Profit capital is below this amount, the Max Ownership Percentage "
             "is applied to this placeholder; once actual For-Profit capital exceeds it, the actual capital is used.",
    )
    saami_cap_percentage = fields.Float(
        string='Max Ownership Percentage (%)',
        config_parameter='saami.cap_percentage',
        help="Maximum percentage of total cooperative For-Profit capital a single member can own (e.g., 5.0 for 5%).",
    )

    # Profit Distribution Accounting
    saami_profit_equity_account_id = fields.Many2one(
        'account.account',
        string='Profit Distribution Equity Account',
        config_parameter='saami.profit_equity_account_id',
        domain="[('account_type', 'in', ('equity', 'equity_unaffected'))]",
        help="Equity / Retained Earnings account debited when profit distribution is allocated.",
    )
    saami_profit_payable_account_id = fields.Many2one(
        'account.account',
        string='Member Profits Payable Account',
        config_parameter='saami.profit_payable_account_id',
        domain="[('account_type', '=', 'liability_current')]",
        help="Current liability account credited when profit distribution is allocated and cleared upon payout.",
    )
    saami_profit_journal_id = fields.Many2one(
        'account.journal',
        string='Profit Distribution Journal',
        config_parameter='saami.profit_journal_id',
        domain="[('type', '=', 'general')]",
        help="Miscellaneous journal used to post profit allocation journal entries.",
    )

    def set_values(self):
        for rec in self:
            if rec.saami_cap_fixed_amount < 0:
                raise ValidationError(_("Fixed Max Member Capital cannot be negative."))
            if rec.saami_cap_percentage < 0 or rec.saami_cap_percentage >= 100:
                raise ValidationError(_("Max Ownership Percentage must be between 0 and 100 (exclusive of 100)."))
        return super().set_values()

    @api.model
    def get_values(self):
        res = super().get_values()
        ICP = self.env['ir.config_parameter'].sudo()
        secret = ICP.get_param('saami.jwt_secret')
        if not secret:
            secret = secrets.token_urlsafe(48)
            ICP.set_param('saami.jwt_secret', secret)
        res.update(
            saami_jwt_secret=secret,
            saami_jwt_expiration_hours=int(ICP.get_param('saami.jwt_expiration_hours', 168)),
            saami_google_client_id=ICP.get_param('saami.google_client_id', ''),
        )
        return res
