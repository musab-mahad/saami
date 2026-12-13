# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import UserError


class SaamiProfitDistribution(models.Model):
    _name = 'saami.profit.distribution'
    _description = 'Saami Cooperative Profit Distribution'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'period_end desc, id desc'

    name = fields.Char(
        string='Distribution Reference',
        readonly=True,
        copy=False,
        default=lambda self: _('New'),
    )
    period_start = fields.Date(
        string='Period Start',
        required=True,
        default=lambda self: fields.Date.today().replace(month=1, day=1),
        tracking=True,
    )
    period_end = fields.Date(
        string='Period End',
        required=True,
        default=lambda self: fields.Date.today().replace(month=12, day=31),
        tracking=True,
    )
    allocation_date = fields.Date(
        string='Allocation / Posting Date',
        required=True,
        default=fields.Date.context_today,
        tracking=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        default=lambda self: self.env.company.currency_id,
        required=True,
    )
    total_profit = fields.Monetary(
        string='Profit to Share',
        currency_field='currency_id',
        required=True,
        tracking=True,
        help="Total cooperative profit (or loss) to be distributed for this period.",
    )
    total_points = fields.Float(
        string='Total Points',
        digits=(16, 4),
        readonly=True,
        copy=False,
    )
    point_value = fields.Float(
        string='Value per Point',
        digits=(12, 6),
        compute='_compute_summary_metrics',
        store=True,
    )
    member_count = fields.Integer(
        string='Eligible Members',
        compute='_compute_summary_metrics',
        store=True,
    )
    allocated_total = fields.Monetary(
        string='Allocated Profit Total',
        currency_field='currency_id',
        compute='_compute_summary_metrics',
        store=True,
    )
    state = fields.Selection([
        ('draft', 'Draft'),
        ('calculating', 'Calculating'),
        ('computed', 'Computed'),
        ('allocated', 'Allocated & Posted'),
        ('cancelled', 'Cancelled'),
    ], string='Status', default='draft', required=True, readonly=True, tracking=True)
    move_id = fields.Many2one(
        'account.move',
        string='Allocation Journal Entry',
        readonly=True,
        copy=False,
    )
    line_ids = fields.One2many(
        'saami.profit.distribution.line',
        'distribution_id',
        string='Member Allocations',
    )

    _sql_constraints = [
        ('uniq_distribution_ref', 'unique(name)', 'Distribution Reference must be unique!'),
    ]

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('saami.profit.distribution') or _('New')
        return super().create(vals_list)

    @api.depends('total_profit', 'total_points', 'line_ids.allocated_profit')
    def _compute_summary_metrics(self):
        for rec in self:
            rec.point_value = (rec.total_profit / rec.total_points) if rec.total_points else 0.0
            rec.member_count = len(rec.line_ids)
            rec.allocated_total = sum(rec.line_ids.mapped('allocated_profit'))

    def action_load_and_compute(self):
        """Load eligible members and compute day-weighted FIFO profit points in bulk SQL."""
        self.ensure_one()
        if self.state not in ('draft', 'computed'):
            raise UserError(_("Members can only be loaded when the distribution is in Draft or Computed state."))
        if not self.period_start or not self.period_end or self.period_end < self.period_start:
            raise UserError(_("Period End must be on or after Period Start."))

        self.write({'state': 'calculating'})
        points_map = self.env['saami.contribution.transaction'].sudo()._compute_fifo_points_for_members(
            self.period_start,
            self.period_end,
        )
        eligible = {mid: vals for mid, vals in points_map.items() if vals['points'] > 0.0}
        if not eligible:
            self.write({'state': 'draft', 'total_points': 0.0})
            raise UserError(_("No eligible For-Profit contributions with positive points found in this period."))

        # Clear previous computed lines cleanly in SQL
        self.env.cr.execute(
            "DELETE FROM saami_profit_distribution_line WHERE distribution_id = %s",
            (self.id,),
        )

        # Fetch partner_ids for eligible members in one query
        member_ids = list(eligible.keys())
        self.env.cr.execute(
            "SELECT id, partner_id FROM saami_member WHERE id = ANY(%s)",
            (member_ids,),
        )
        partner_map = dict(self.env.cr.fetchall())

        total_points = sum(v['points'] for v in eligible.values())
        uid = self.env.uid
        curr_id = self.currency_id.id

        # Bulk insert in chunks for 100k-member scalability
        rows = []
        for mid, vals in eligible.items():
            rows.append((
                self.id,
                mid,
                partner_map.get(mid),
                curr_id,
                vals['capital_at_close'],
                vals['points'],
                0.0,
                0.0,
                uid,
                uid,
            ))

        batch_size = 5000
        insert_sql = """
            INSERT INTO saami_profit_distribution_line (
                distribution_id, member_id, partner_id, currency_id,
                capital_at_close, points, share_percentage,
                allocated_profit, create_uid, write_uid, create_date, write_date
            ) VALUES %s
        """
        from psycopg2.extras import execute_values
        template = "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())"
        for i in range(0, len(rows), batch_size):
            execute_values(self.env.cr, insert_sql, rows[i:i + batch_size], template=template)

        self.invalidate_recordset(['line_ids'])
        self.write({
            'total_points': round(total_points, 4),
            'state': 'computed',
        })

        if self.total_profit:
            self._distribute_profit_on_lines()
        self._compute_summary_metrics()
        return True

    def _distribute_profit_on_lines(self):
        """Compute share_percentage and allocated_profit across all lines in SQL."""
        self.ensure_one()
        if not self.total_points or self.total_points <= 0.0:
            raise UserError(_("Total points must be greater than zero before distributing profit."))

        self.env.flush_all()
        self.env.cr.execute("""
            UPDATE saami_profit_distribution_line
            SET
                share_percentage = ROUND(((points / %s) * 100.0)::numeric, 4),
                allocated_profit = ROUND(((points / %s) * %s)::numeric, 2),
                write_uid = %s,
                write_date = NOW()
            WHERE distribution_id = %s
        """, (
            self.total_points,
            self.total_points, self.total_profit,
            self.env.uid,
            self.id,
        ))

        # Reconcile any 1-cent rounding residual on the highest-points line
        self.env.cr.execute(
            "SELECT COALESCE(SUM(allocated_profit), 0.0) FROM saami_profit_distribution_line WHERE distribution_id = %s",
            (self.id,),
        )
        sum_allocated = float(self.env.cr.fetchone()[0] or 0.0)
        diff = round(float(self.total_profit) - sum_allocated, 2)
        if abs(diff) >= 0.01:
            self.env.cr.execute("""
                UPDATE saami_profit_distribution_line
                SET allocated_profit = allocated_profit + %s
                WHERE id = (
                    SELECT id FROM saami_profit_distribution_line
                    WHERE distribution_id = %s
                    ORDER BY points DESC, id ASC
                    LIMIT 1
                )
            """, (diff, self.id))

        self.env['saami.profit.distribution.line'].invalidate_model()
        self._compute_summary_metrics()

    def action_distribute_profit(self):
        """Recalculate each member's share % and allocated profit from Total Profit."""
        self.ensure_one()
        if self.state != 'computed':
            raise UserError(_("Load members first before distributing profit."))
        if not self.line_ids:
            raise UserError(_("No member lines loaded. Click 'Load / Recalculate Members' first."))
        if not self.total_profit:
            raise UserError(_("Please enter a non-zero Profit to Share amount."))
        self._distribute_profit_on_lines()
        return True

    def _get_accounting_config(self):
        """Fetch and strictly validate profit distribution accounting settings (no silent fallbacks)."""
        ICP = self.env['ir.config_parameter'].sudo()
        equity_id = int(ICP.get_param('saami.profit_equity_account_id') or 0)
        payable_id = int(ICP.get_param('saami.profit_payable_account_id') or 0)
        journal_id = int(ICP.get_param('saami.profit_journal_id') or 0)

        equity_acc = self.env['account.account'].browse(equity_id).exists() if equity_id else self.env['account.account']
        payable_acc = self.env['account.account'].browse(payable_id).exists() if payable_id else self.env['account.account']
        journal = self.env['account.journal'].browse(journal_id).exists() if journal_id else self.env['account.journal']

        if not equity_acc or not payable_acc or not journal:
            raise UserError(_(
                "Profit Distribution Accounting is not configured. Please set "
                "Profit Distribution Equity Account, Member Profits Payable Account, "
                "and Profit Distribution Journal in Saami Settings."
            ))
        return equity_acc, payable_acc, journal

    def action_allocate(self):
        """Post one summary Journal Entry and lock the profit distribution."""
        self.ensure_one()
        if self.state != 'computed':
            raise UserError(_("Profit distribution must be in Computed state before allocating."))
        if not self.line_ids:
            raise UserError(_("Cannot allocate an empty profit distribution."))
        if not self.total_profit:
            raise UserError(_("Profit to Share must be non-zero."))

        self._distribute_profit_on_lines()
        equity_acc, payable_acc, journal = self._get_accounting_config()

        amt = abs(float(self.total_profit))
        label = f"Profit Distribution {self.name} ({self.period_start} to {self.period_end})"
        if self.total_profit > 0:
            debit_acc, credit_acc = equity_acc, payable_acc
        else:
            debit_acc, credit_acc = payable_acc, equity_acc

        move = self.env['account.move'].sudo().create({
            'move_type': 'entry',
            'journal_id': journal.id,
            'date': self.allocation_date,
            'ref': label,
            'line_ids': [
                (0, 0, {
                    'account_id': debit_acc.id,
                    'name': label,
                    'debit': amt,
                    'credit': 0.0,
                }),
                (0, 0, {
                    'account_id': credit_acc.id,
                    'name': label,
                    'debit': 0.0,
                    'credit': amt,
                }),
            ],
        })
        move.action_post()

        self.write({
            'move_id': move.id,
            'state': 'allocated',
        })
        self.env.flush_all()

        # Bulk-insert profit movements (credit each member's profit account) and update member balances in SQL
        self.env.cr.execute("""
            INSERT INTO saami_profit_movement (
                member_id, partner_id, currency_id, date, movement_type,
                amount, distribution_id, move_id, note,
                create_uid, write_uid, create_date, write_date
            )
            SELECT
                l.member_id, l.partner_id, l.currency_id, %s, 'allocation',
                l.allocated_profit, %s, %s, %s,
                %s, %s, NOW(), NOW()
            FROM saami_profit_distribution_line l
            WHERE l.distribution_id = %s AND l.allocated_profit != 0.0
        """, (
            self.allocation_date, self.id, move.id, label,
            self.env.uid, self.env.uid, self.id,
        ))

        self.env.cr.execute("""
            UPDATE saami_member m
            SET
                total_profit_earned = COALESCE(agg.earned, 0.0),
                total_profit_reinvested = COALESCE(agg.reinvested, 0.0),
                total_profit_withdrawn = COALESCE(agg.withdrawn, 0.0),
                profit_balance = ROUND((COALESCE(agg.earned, 0.0) - COALESCE(agg.reinvested, 0.0) - COALESCE(agg.withdrawn, 0.0))::numeric, 2)
            FROM (
                SELECT
                    pm.member_id,
                    SUM(CASE WHEN pm.movement_type = 'allocation' THEN pm.amount ELSE 0.0 END) AS earned,
                    SUM(CASE WHEN pm.movement_type = 'reinvestment' THEN ABS(pm.amount) ELSE 0.0 END) AS reinvested,
                    SUM(CASE WHEN pm.movement_type = 'withdrawal' THEN ABS(pm.amount) ELSE 0.0 END) AS withdrawn
                FROM saami_profit_movement pm
                WHERE pm.member_id IN (
                    SELECT member_id FROM saami_profit_distribution_line WHERE distribution_id = %s
                )
                GROUP BY pm.member_id
            ) agg
            WHERE m.id = agg.member_id
        """, (self.id,))
        self.env['saami.profit.movement'].invalidate_model()
        self.env['saami.member'].invalidate_model([
            'total_profit_earned', 'total_profit_reinvested', 'total_profit_withdrawn', 'profit_balance',
        ])
        return True

    def action_cancel(self):
        for rec in self:
            if rec.state == 'allocated':
                raise UserError(_("Cannot cancel an allocated profit distribution. Reverse its Journal Entry first."))
            rec.state = 'cancelled'

    def action_view_journal_entry(self):
        self.ensure_one()
        if not self.move_id:
            raise UserError(_("No Journal Entry has been posted for this distribution yet."))
        return {
            'name': _('Allocation Journal Entry'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'view_mode': 'form',
            'res_id': self.move_id.id,
            'target': 'current',
        }


class SaamiProfitDistributionLine(models.Model):
    _name = 'saami.profit.distribution.line'
    _description = 'Saami Profit Distribution Line'
    _order = 'points desc, id asc'

    distribution_id = fields.Many2one(
        'saami.profit.distribution',
        string='Profit Distribution',
        required=True,
        ondelete='cascade',
        index=True,
    )
    member_id = fields.Many2one(
        'saami.member',
        string='Member',
        required=True,
        ondelete='restrict',
        index=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Partner',
        related='member_id.partner_id',
        store=True,
        index=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='distribution_id.currency_id',
        store=True,
    )
    capital_at_close = fields.Monetary(
        string='Capital at Close',
        currency_field='currency_id',
        readonly=True,
    )
    points = fields.Float(
        string='Points',
        digits=(16, 4),
        readonly=True,
    )
    share_percentage = fields.Float(
        string='Share (%)',
        digits=(8, 4),
        readonly=True,
    )
    allocated_profit = fields.Monetary(
        string='Allocated Profit',
        currency_field='currency_id',
        readonly=True,
    )

    _sql_constraints = [
        ('uniq_distribution_member', 'unique(distribution_id, member_id)',
         'A member can only appear once per profit distribution run!'),
    ]

    def action_open_member(self):
        self.ensure_one()
        return {
            'name': _('Member Profile'),
            'type': 'ir.actions.act_window',
            'res_model': 'saami.member',
            'view_mode': 'form',
            'res_id': self.member_id.id,
            'target': 'current',
        }
