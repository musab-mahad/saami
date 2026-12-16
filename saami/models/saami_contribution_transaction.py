# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import UserError
from datetime import timedelta
from dateutil.relativedelta import relativedelta


IMMUTABLE_LEDGER_FIELDS = {
    'member_id',
    'application_id',
    'partner_id',
    'transaction_type',
    'contribution_category',
    'entry_kind',
    'date',
    'effective_date',
    'amount',
    'currency_id',
    'processing_fee_percentage',
    'processing_fee_amount',
    'total_charged',
    'invoice_id',
    'payment_id',
    'external_reference',
}


class SaamiContributionTransaction(models.Model):
    _name = 'saami.contribution.transaction'
    _description = 'Saami Contribution Transaction'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(
        string='Transaction Reference',
        readonly=True,
        copy=False,
        default=lambda self: _('New'),
    )
    member_id = fields.Many2one(
        'saami.member',
        string='Member',
        required=False,
        ondelete='cascade',
        index=True,
        tracking=True,
    )
    application_id = fields.Many2one(
        'saami.member.application',
        string='Application',
        ondelete='set null',
        index=True,
        tracking=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Partner',
        compute='_compute_partner_id',
        store=True,
        readonly=False,
        index=True,
    )

    @api.depends('member_id.partner_id', 'application_id.partner_id')
    def _compute_partner_id(self):
        for tx in self:
            if tx.member_id and tx.member_id.partner_id:
                tx.partner_id = tx.member_id.partner_id
            elif tx.application_id and tx.application_id.partner_id:
                tx.partner_id = tx.application_id.partner_id
            elif not tx.partner_id:
                tx.partner_id = False
    tracker_id = fields.Many2one(
        'saami.contribution.tracker',
        string='Contributions Tracker',
        ondelete='set null',
        index=True,
        help="The monthly contribution tracker period this payment settles.",
    )
    transaction_type = fields.Selection([
        ('monthly_contribution', 'Monthly Capital Contribution'),
        ('registration_fee', 'Registration Fee'),
        ('additional_capital', 'Additional Capital Contribution'),
        ('charity_contribution', 'Charity Contribution'),
    ], string='Transaction Type', default='monthly_contribution', required=True, tracking=True)
    contribution_category = fields.Selection([
        ('for_profit', 'For Profit'),
        ('for_charity', 'For Charity'),
    ], string='Contribution Category', index=True, tracking=True)
    entry_kind = fields.Selection([
        ('deposit', 'Deposit'),
        ('withdrawal', 'Withdrawal'),
        ('adjustment', 'Adjustment'),
    ], string='Entry Kind', default='deposit', required=True, tracking=True)

    date = fields.Date(
        string='Payment Date',
        default=fields.Date.context_today,
        required=True,
        tracking=True,
    )
    effective_date = fields.Date(
        string='Effective Date',
        compute='_compute_effective_date',
        store=True,
        readonly=False,
        index=True,
        tracking=True,
        help="Date from which this contribution starts earning profit points (1st of the following month for For-Profit deposits, or exact date for withdrawals).",
    )
    related_transaction_id = fields.Many2one(
        'saami.contribution.transaction',
        string='Related Ledger Line',
        copy=False,
        ondelete='restrict',
        help="Original transaction referenced by a reversal, withdrawal, or adjustment.",
    )
    reason = fields.Char(
        string='Reason / Notes',
        tracking=True,
    )
    amount = fields.Monetary(
        string='Amount Paid',
        currency_field='currency_id',
        required=True,
        tracking=True,
    )
    processing_fee_percentage = fields.Float(
        string='Processing Fee (%)',
        digits=(5, 2),
        readonly=True,
        copy=False,
    )
    processing_fee_amount = fields.Monetary(
        string='Processing Fee Amount',
        currency_field='currency_id',
        readonly=True,
        copy=False,
    )
    total_charged = fields.Monetary(
        string='Total Charged',
        currency_field='currency_id',
        readonly=True,
        copy=False,
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        default=lambda self: self.env.company.currency_id,
        required=True,
    )
    payment_method = fields.Char(
        string='Payment Channel',
        help="Payment gateway, e.g. WaafiPay, M-Pesa, Bank Transfer, Cash",
    )
    payer_phone = fields.Char(
        string='Payer Phone',
        tracking=True,
        help="The mobile phone number used to make the payment.",
    )
    external_reference = fields.Char(
        string='External Gateway Ref',
        copy=False,
        help="Transaction ID or receipt code from payment provider (e.g. M-Pesa receipt)",
    )
    invoice_id = fields.Many2one(
        'account.move',
        string='Invoice',
        readonly=True,
        copy=False,
    )
    payment_id = fields.Many2one(
        'account.payment',
        string='Accounting Payment',
        readonly=True,
        copy=False,
    )
    state = fields.Selection([
        ('draft', 'Draft'),
        ('pending', 'Pending Confirmation'),
        ('paid', 'Paid'),
        ('failed', 'Failed'),
        ('cancelled', 'Cancelled'),
    ], string='Status', default='draft', tracking=True)
    email_sent = fields.Boolean(
        string='Receipt Email Sent',
        default=False,
        copy=False,
    )

    _sql_constraints = [
        ('uniq_transaction_reference', 'unique(name)', 'Transaction Reference must be unique!'),
    ]

    def _auto_init(self):
        res = super()._auto_init()
        self.env.cr.execute("""
            CREATE INDEX IF NOT EXISTS idx_saami_tx_profit_ledger
            ON saami_contribution_transaction (state, contribution_category, member_id, effective_date);
        """)
        self.env.cr.execute("""
            CREATE INDEX IF NOT EXISTS idx_saami_tx_category_date
            ON saami_contribution_transaction (state, contribution_category, date);
        """)
        return res

    @api.depends('date', 'entry_kind', 'contribution_category', 'transaction_type')
    def _compute_effective_date(self):
        for tx in self:
            if tx.transaction_type == 'registration_fee' or not tx.date:
                tx.effective_date = False
            elif tx.entry_kind == 'deposit' and tx.contribution_category == 'for_profit':
                tx.effective_date = (tx.date + relativedelta(months=1)).replace(day=1)
            else:
                tx.effective_date = tx.date

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('saami.contribution.transaction') or _('New')
        records = super().create(vals_list)
        paid_members = records.filtered(lambda r: r.state == 'paid' and r.member_id).mapped('member_id')
        if paid_members:
            paid_members._recompute_capital_totals()
        return records

    def write(self, vals):
        if IMMUTABLE_LEDGER_FIELDS.intersection(vals.keys()):
            linking_approved = (
                self.env.context.get('saami_link_approved_member')
                and set(vals.keys()) <= {'member_id', 'partner_id'}
                and all(r.transaction_type == 'registration_fee' and not r.member_id for r in self)
            )
            if not linking_approved:
                paid_recs = self.filtered(lambda r: r.state == 'paid')
                if paid_recs:
                    raise UserError(_(
                        "Paid ledger transactions are immutable and cannot be modified (%s). "
                        "Create an adjustment or withdrawal line instead."
                    ) % ', '.join(paid_recs.mapped('name')))
        old_states = {r.id: r.state for r in self}
        res = super().write(vals)
        if 'state' in vals or 'amount' in vals or 'contribution_category' in vals or 'member_id' in vals:
            affected_members = self.filtered(
                lambda r: r.member_id and (r.state == 'paid' or old_states.get(r.id) == 'paid')
            ).mapped('member_id')
            if affected_members:
                affected_members._recompute_capital_totals()
        return res

    def unlink(self):
        paid_recs = self.filtered(lambda r: r.state == 'paid')
        if paid_recs:
            raise UserError(_(
                "Paid ledger transactions cannot be deleted (%s). "
                "Create an adjustment or withdrawal line instead."
            ) % ', '.join(paid_recs.mapped('name')))
        return super().unlink()

    def _send_contribution_paid_email(self):
        """Send email receipt for For-Profit or For-Charity contribution (async via queue_job)."""
        self = self.sudo()
        profit_tpl = self.env.ref('saami.mail_template_contribution_received', raise_if_not_found=False)
        charity_tpl = self.env.ref('saami.mail_template_charity_contribution_received', raise_if_not_found=False)
        for rec in self:
            if rec.email_sent or rec.state != 'paid' or not rec.member_id:
                continue
            template = charity_tpl if rec.contribution_category == 'for_charity' else profit_tpl
            if not template:
                continue
            template.send_mail(rec.id, force_send=True)
            rec.email_sent = True

    def action_mark_paid(self):
        """Confirm payment and recompute linked tracker."""
        self.write({'state': 'paid'})
        for rec in self:
            if rec.tracker_id:
                rec.tracker_id._compute_actual_amount()
                rec.tracker_id._compute_state()
            if hasattr(rec, 'with_delay'):
                rec.sudo().with_delay()._send_contribution_paid_email()
            else:
                rec.sudo()._send_contribution_paid_email()

    def action_cancel(self):
        self.write({'state': 'cancelled'})
        for rec in self:
            if rec.tracker_id:
                rec.tracker_id._compute_actual_amount()
                rec.tracker_id._compute_state()

    @api.model
    def _compute_member_cap_status(self, member, lock=False):
        """
        Compute cooperative total For-Profit capital, member's capital, ownership %,
        and the dynamic maximum additional For-Profit contribution allowed.
        Evaluates Max Ownership Percentage against max(actual_total_capital, placeholder_capital).
        """
        if not member:
            raise UserError(_("Member is required to compute ownership cap status."))

        if lock:
            self.env.cr.execute("SELECT pg_advisory_xact_lock(hashtext('saami_for_profit_cap'))")

        self.env.flush_all()
        ICP = self.env['ir.config_parameter'].sudo()
        placeholder_capital = float(ICP.get_param('saami.cap_fixed_amount') or 0.0)
        cap_percentage = float(ICP.get_param('saami.cap_percentage') or 0.0)

        if placeholder_capital <= 0.0 or cap_percentage <= 0.0:
            raise UserError(_(
                "Ownership cap settings are not configured. "
                "Please set both Placeholder Cooperative Capital (> 0) and Max Ownership Percentage (> 0) in Saami Settings."
            ))
        if cap_percentage >= 100.0:
            raise UserError(_("Max Ownership Percentage must be less than 100%."))

        self.env.cr.execute("""
            SELECT
                COALESCE(SUM(amount), 0.0) AS total_capital,
                COALESCE(SUM(CASE WHEN member_id = %s THEN amount ELSE 0.0 END), 0.0) AS member_capital
            FROM saami_contribution_transaction
            WHERE state = 'paid' AND contribution_category = 'for_profit'
        """, (member.id,))
        row = self.env.cr.fetchone()
        total_capital = float(row[0] or 0.0)
        member_capital = float(row[1] or 0.0)

        pct = cap_percentage / 100.0
        if total_capital <= placeholder_capital:
            active_mode = 'placeholder'
            effective_capital = placeholder_capital
            max_member_capital = pct * placeholder_capital
            max_allowed_additional = round(max(0.0, max_member_capital - member_capital), 2)
        else:
            active_mode = 'actual'
            effective_capital = total_capital
            max_allowed_additional = round(max(0.0, ((pct * total_capital) - member_capital) / (1.0 - pct)), 2)

        ownership_percentage = round((member_capital / total_capital) * 100.0, 4) if total_capital > 0.0 else 0.0

        return {
            'total_capital': round(total_capital, 2),
            'member_capital': round(member_capital, 2),
            'ownership_percentage': ownership_percentage,
            'placeholder_capital': round(placeholder_capital, 2),
            'effective_capital': round(effective_capital, 2),
            'max_percentage': round(cap_percentage, 2),
            'active_mode': active_mode,
            'max_allowed_additional': max_allowed_additional,
        }

    @api.model
    def _check_for_profit_cap(self, member, amount, lock=True):
        """Return (is_allowed, cap_status) for a proposed For-Profit contribution amount."""
        status = self._compute_member_cap_status(member, lock=lock)
        is_allowed = round(float(amount or 0.0), 2) <= status['max_allowed_additional']
        return is_allowed, status

    @api.model
    def _validate_for_profit_cap(self, member, amount, lock=True):
        """Raise UserError if a proposed For-Profit contribution exceeds the dynamic ownership cap."""
        is_allowed, status = self._check_for_profit_cap(member, amount, lock=lock)
        if not is_allowed:
            raise UserError(_(
                "Contribution of %(amount).2f exceeds your maximum allowed ownership limit. "
                "The maximum additional For-Profit contribution you can currently make is %(remaining).2f.",
                amount=float(amount or 0.0),
                remaining=status['max_allowed_additional'],
            ))
        return status

    @api.model
    def _compute_fifo_points_for_members(self, period_start, period_end, member_ids=None):
        """
        Compute day-weighted profit points and closing capital for members in [period_start, period_end]
        using FIFO consumption of oldest active For-Profit deposit layers on withdrawals.

        Rules:
        - Deposits earn from max(effective_date, period_start) through period_end (inclusive).
        - Withdrawals consume oldest active layers first (FIFO) and stop those funds from earning
          on withdrawal.date (so they earn through withdrawal.date - 1 day).
        - Single SQL scan over indexed ledger rows for 100k+ member scalability.
        """
        if not period_start or not period_end or period_end < period_start:
            raise UserError(_("Invalid profit period: period_end must be on or after period_start."))

        self.env.flush_all()
        params = [period_end]
        member_filter_sql = ""
        if member_ids:
            member_filter_sql = " AND member_id = ANY(%s)"
            params.append(list(member_ids))

        self.env.cr.execute(f"""
            SELECT
                member_id,
                effective_date,
                amount
            FROM saami_contribution_transaction
            WHERE state = 'paid'
              AND contribution_category = 'for_profit'
              AND member_id IS NOT NULL
              AND effective_date IS NOT NULL
              AND effective_date <= %s
              {member_filter_sql}
            ORDER BY member_id ASC, effective_date ASC, id ASC
        """, params)

        results = {}
        current_member = None
        layers = []
        capital_at_close = 0.0

        def _finalize_member(mid, member_layers, cap_close, pre_withdraw_points):
            pts = pre_withdraw_points
            for layer in member_layers:
                rem = layer['remaining']
                if rem <= 0.0:
                    continue
                active_start = max(layer['effective_date'], period_start)
                if period_end >= active_start:
                    days = (period_end - active_start).days + 1
                    pts += rem * days
            if pts > 0.0 or cap_close != 0.0:
                results[mid] = {
                    'points': round(pts, 4),
                    'capital_at_close': round(cap_close, 2),
                }

        pre_withdraw_points = 0.0
        layer_idx = 0

        for mid, eff_date, amt in self.env.cr.fetchall():
            amt = float(amt or 0.0)
            if mid != current_member:
                if current_member is not None:
                    _finalize_member(current_member, layers, capital_at_close, pre_withdraw_points)
                current_member = mid
                layers = []
                capital_at_close = 0.0
                pre_withdraw_points = 0.0
                layer_idx = 0

            capital_at_close += amt
            if amt > 0.0:
                layers.append({'effective_date': eff_date, 'remaining': amt})
            elif amt < 0.0:
                to_consume = -amt
                stop_day = eff_date - timedelta(days=1)
                while to_consume > 1e-9 and layer_idx < len(layers):
                    layer = layers[layer_idx]
                    if layer['remaining'] <= 1e-9:
                        layer_idx += 1
                        continue
                    consumed = min(layer['remaining'], to_consume)
                    layer['remaining'] -= consumed
                    to_consume -= consumed
                    if eff_date > period_start:
                        active_start = max(layer['effective_date'], period_start)
                        active_end = min(stop_day, period_end)
                        if active_end >= active_start:
                            days = (active_end - active_start).days + 1
                            pre_withdraw_points += consumed * days
                    if layer['remaining'] <= 1e-9:
                        layer_idx += 1

        if current_member is not None:
            _finalize_member(current_member, layers, capital_at_close, pre_withdraw_points)

        return results

    @api.model
    def _compute_member_period_points(self, member_id, period_start, period_end):
        """Return {'points': float, 'capital_at_close': float} for a single member."""
        res = self._compute_fifo_points_for_members(period_start, period_end, member_ids=[member_id])
        return res.get(member_id, {'points': 0.0, 'capital_at_close': 0.0})
