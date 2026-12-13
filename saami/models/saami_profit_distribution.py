# -*- coding: utf-8 -*-
from odoo import models, fields, api, _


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
    paid_amount = fields.Monetary(
        string='Paid / Reinvested Amount',
        currency_field='currency_id',
        default=0.0,
        readonly=True,
    )
    remaining_amount = fields.Monetary(
        string='Remaining Unpaid',
        currency_field='currency_id',
        compute='_compute_remaining_amount',
        store=True,
    )
    payout_state = fields.Selection([
        ('unpaid', 'Unpaid'),
        ('paid', 'Paid'),
        ('reinvested', 'Reinvested'),
    ], string='Payout Status', default='unpaid', required=True, index=True)
    payment_id = fields.Many2one(
        'account.payment',
        string='Payout Payment',
        readonly=True,
        copy=False,
    )
    reinvest_transaction_id = fields.Many2one(
        'saami.contribution.transaction',
        string='Reinvestment Transaction',
        readonly=True,
        copy=False,
    )
    reinvest_move_id = fields.Many2one(
        'account.move',
        string='Reinvestment Clearing JE',
        readonly=True,
        copy=False,
    )

    _sql_constraints = [
        ('uniq_distribution_member', 'unique(distribution_id, member_id)',
         'A member can only appear once per profit distribution run!'),
    ]

    @api.depends('allocated_profit', 'paid_amount')
    def _compute_remaining_amount(self):
        for rec in self:
            rec.remaining_amount = round((rec.allocated_profit or 0.0) - (rec.paid_amount or 0.0), 2)
