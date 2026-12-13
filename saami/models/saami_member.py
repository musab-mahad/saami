# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError


class SaamiMember(models.Model):
    _name = 'saami.member'
    _description = 'Saami Member'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'
    _rec_names_search = ['name', 'full_name']

    name = fields.Char(
        string='Member Number',
        readonly=True,
        copy=False,
        default=lambda self: _('New'),
    )
    application_id = fields.Many2one('saami.member.application', string='Application', readonly=True)
    partner_id = fields.Many2one('res.partner', string='Partner', required=True, ondelete='restrict')
    user_id = fields.Many2one('res.users', string='User Account', compute='_compute_user_id', store=True)

    first_name = fields.Char(string='First Name', required=True, tracking=True)
    middle_name = fields.Char(string='Middle Name', required=True, tracking=True)
    last_name = fields.Char(string='Last Name', required=True, tracking=True)
    full_name = fields.Char(string='Full Name', compute='_compute_full_name', store=True)

    mobile = fields.Char(
        string='Mobile',
        compute='_compute_mobile',
        inverse='_inverse_mobile',
        store=True,
        tracking=True,
    )
    email = fields.Char(
        string='Email',
        compute='_compute_email',
        inverse='_inverse_email',
        store=True,
        tracking=True,
    )

    mother_name = fields.Char(string='Mother Name', required=True)
    date_of_birth = fields.Date(string='Date of Birth', required=True)
    gender = fields.Selection([
        ('male', 'Male'),
        ('female', 'Female'),
    ], string='Gender', required=True)
    education_level = fields.Char(string='Education Level')

    # Address / Location
    country_id = fields.Many2one('res.country', string='Country of Residence', required=True)
    state_id = fields.Many2one('res.country.state', string='Home Region', domain="[('country_id.code', '=', 'SO')]")
    district_id = fields.Many2one('saami.district', string='Home District', domain="[('state_id', '=?', state_id)]")
    district = fields.Char(string='District')
    residence_address = fields.Text(string='Address of Residence')

    # Next of Kin (1 person)
    kin_name = fields.Char(string='Next of Kin Name')
    kin_relation = fields.Char(string='Next of Kin Relation')
    kin_mobile = fields.Char(string='Next of Kin Mobile')
    kin_document_type = fields.Char(string='Next of Kin Document Type')
    kin_document_country_id = fields.Many2one('res.country', string='Next of Kin Document Country')
    kin_document_number = fields.Char(string='Next of Kin Document Number')

    # KYC Attachments & Optional Member ID Metadata
    photo = fields.Binary(string='Photo', attachment=True)
    identity_file = fields.Binary(string='Identity Document', attachment=True)
    identity_filename = fields.Char(
        string='Identity Filename',
        compute='_compute_identity_filename',
        store=True,
        readonly=False,
        copy=False,
    )
    id_document_type = fields.Char(string='ID Document Type')
    id_document_country_id = fields.Many2one('res.country', string='ID Document Country')
    id_document_number = fields.Char(string='ID Document Number')

    state = fields.Selection([
        ('active', 'Active'),
        ('suspended', 'Suspended'),
    ], string='Status', default='active', tracking=True)

    tracker_ids = fields.One2many(
        'saami.contribution.tracker',
        'member_id',
        string='Contribution Trackers',
    )
    transaction_ids = fields.One2many(
        'saami.contribution.transaction',
        'member_id',
        string='Contribution Transactions',
    )
    total_contributions = fields.Monetary(
        string='Total Contributions',
        compute='_compute_total_contributions',
        store=True,
        currency_field='currency_id',
    )
    for_profit_capital = fields.Monetary(
        string='For-Profit Capital',
        currency_field='currency_id',
        readonly=True,
        copy=False,
        help="Net For-Profit share capital from paid ledger transactions (deposits + withdrawals + adjustments).",
    )
    charity_contributions_total = fields.Monetary(
        string='Charity Contributions',
        currency_field='currency_id',
        readonly=True,
        copy=False,
        help="Total For-Charity contributions from paid ledger transactions (excluded from share capital and ownership cap).",
    )
    profit_line_ids = fields.One2many(
        'saami.profit.distribution.line',
        'member_id',
        string='Profit Allocations',
    )
    profit_movement_ids = fields.One2many(
        'saami.profit.movement',
        'member_id',
        string='Profit Account Ledger',
    )
    total_profit_earned = fields.Monetary(
        string='Total Profit Earned',
        currency_field='currency_id',
        readonly=True,
        copy=False,
        help="Cumulative profit allocated to this member across posted profit distributions.",
    )
    total_profit_reinvested = fields.Monetary(
        string='Total Profit Reinvested',
        currency_field='currency_id',
        readonly=True,
        copy=False,
    )
    total_profit_withdrawn = fields.Monetary(
        string='Total Profit Withdrawn',
        currency_field='currency_id',
        readonly=True,
        copy=False,
    )
    profit_balance = fields.Monetary(
        string='Available Profit Balance',
        currency_field='currency_id',
        readonly=True,
        copy=False,
        help="Available profit balance that the member can withdraw or reinvest.",
    )
    invoice_count = fields.Integer(string='Invoices Count', compute='_compute_invoice_count')
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        default=lambda self: self.env.company.currency_id,
    )

    _sql_constraints = [
        ('uniq_member_number', 'unique(name)', 'Member Number must be unique!'),
        ('uniq_member_partner', 'unique(partner_id)', 'A member record already exists for this partner!'),
    ]

    @api.depends('partner_id.user_ids')
    def _compute_user_id(self):
        for rec in self:
            rec.user_id = rec.partner_id.user_ids[:1] if rec.partner_id and rec.partner_id.user_ids else False

    @api.depends('first_name', 'middle_name', 'last_name')
    def _compute_full_name(self):
        for rec in self:
            names = [rec.first_name, rec.middle_name, rec.last_name]
            rec.full_name = ' '.join(filter(None, names))

    @api.depends('name', 'full_name')
    def _compute_display_name(self):
        for rec in self:
            if rec.name and rec.full_name:
                rec.display_name = f"[{rec.name}] {rec.full_name}"
            else:
                rec.display_name = rec.full_name or rec.name or ''

    @api.depends('identity_file', 'name')
    def _compute_identity_filename(self):
        for rec in self:
            if rec.identity_file and not rec.identity_filename:
                rec.identity_filename = f"{rec.name or 'identity'}_document"
            elif not rec.identity_file:
                rec.identity_filename = False

    @api.depends('partner_id.phone')
    def _compute_mobile(self):
        for rec in self:
            rec.mobile = rec.partner_id.phone

    def _inverse_mobile(self):
        for rec in self:
            if rec.partner_id and rec.mobile:
                rec.partner_id.phone = rec.mobile

    @api.depends('partner_id.email')
    def _compute_email(self):
        for rec in self:
            rec.email = rec.partner_id.email

    def _inverse_email(self):
        ResUsers = self.env['res.users'].sudo()
        for rec in self:
            if rec.partner_id and rec.email:
                ResUsers._saami_sync_login_email(rec.partner_id, rec.email, extra_users=rec.user_id)

    @api.depends('tracker_ids.actual_amount')
    def _compute_total_contributions(self):
        for rec in self:
            rec.total_contributions = sum(rec.tracker_ids.mapped('actual_amount'))

    def _recompute_capital_totals(self):
        """Recompute stored for_profit_capital and charity_contributions_total using a single SQL _read_group."""
        if not self:
            return
        grouped = self.env['saami.contribution.transaction'].sudo()._read_group(
            domain=[
                ('member_id', 'in', self.ids),
                ('state', '=', 'paid'),
                ('contribution_category', 'in', ('for_profit', 'for_charity')),
            ],
            groupby=['member_id', 'contribution_category'],
            aggregates=['amount:sum'],
        )
        totals = {mid: {'for_profit': 0.0, 'for_charity': 0.0} for mid in self.ids}
        for member, category, total_amt in grouped:
            if member and category in ('for_profit', 'for_charity'):
                totals[member.id][category] = float(total_amt or 0.0)
        for rec in self:
            vals = totals.get(rec.id, {'for_profit': 0.0, 'for_charity': 0.0})
            rec.sudo().write({
                'for_profit_capital': vals['for_profit'],
                'charity_contributions_total': vals['for_charity'],
            })

    def _recompute_profit_totals(self):
        """Recompute profit earned, reinvested, withdrawn, and balance via a single SQL _read_group."""
        if not self:
            return
        self.env.flush_all()
        grouped = self.env['saami.profit.movement'].sudo()._read_group(
            domain=[('member_id', 'in', self.ids)],
            groupby=['member_id', 'movement_type'],
            aggregates=['amount:sum'],
        )
        totals = {mid: {'allocation': 0.0, 'reinvestment': 0.0, 'withdrawal': 0.0} for mid in self.ids}
        for member, mtype, amt in grouped:
            if member and mtype in ('allocation', 'reinvestment', 'withdrawal'):
                totals[member.id][mtype] = float(amt or 0.0)
        for rec in self:
            vals = totals.get(rec.id, {'allocation': 0.0, 'reinvestment': 0.0, 'withdrawal': 0.0})
            earned = round(vals['allocation'], 2)
            reinvested = round(abs(vals['reinvestment']), 2)
            withdrawn = round(abs(vals['withdrawal']), 2)
            balance = round(earned - reinvested - withdrawn, 2)
            rec.sudo().write({
                'total_profit_earned': earned,
                'total_profit_reinvested': reinvested,
                'total_profit_withdrawn': withdrawn,
                'profit_balance': balance,
            })

    def action_reinvest_profit_amount(self, amount):
        """
        Reinvest a specified amount from this member's profit_balance into For-Profit capital.
        Enforces available balance, ownership cap, clears Member Profits Payable, and appends ledger lines.
        """
        self.ensure_one()
        amount = round(float(amount or 0.0), 2)
        if amount <= 0.0:
            raise UserError(_("Reinvestment amount must be greater than zero."))

        _bal, _res, available = self.env['saami.withdrawal.request'].sudo()._get_available_profit_balance(self, lock=True)
        if amount > available:
            raise UserError(_(
                "Requested reinvestment (%(amt).2f) exceeds available profit balance (%(avail).2f).",
                amt=amount, avail=available,
            ))

        Tx = self.env['saami.contribution.transaction'].sudo()
        Tx._validate_for_profit_cap(self, amount, lock=True)

        _equity_acc, payable_acc, journal = self.env['saami.profit.distribution'].sudo()._get_accounting_config()
        contrib_prod = self.env['saami.product'].sudo().search([
            ('purpose', '=', 'contribution'),
            ('is_active', '=', True),
        ], limit=1)
        if not contrib_prod or not contrib_prod.product_id:
            raise UserError(_("No active Saami Product configured for purpose 'contribution'."))

        capital_acc = (
            contrib_prod.product_id.property_account_income_id
            or contrib_prod.product_id.categ_id.property_account_income_categ_id
        )
        if not capital_acc:
            raise UserError(_(
                "No Income / Capital account configured on product '%s' or its category.",
                contrib_prod.product_id.display_name,
            ))

        today = fields.Date.context_today(self)
        label = f"Profit Reinvestment - {self.name}"
        move = self.env['account.move'].sudo().create({
            'move_type': 'entry',
            'journal_id': journal.id,
            'date': today,
            'ref': label,
            'line_ids': [
                (0, 0, {
                    'account_id': payable_acc.id,
                    'partner_id': self.partner_id.id if self.partner_id else False,
                    'name': label,
                    'debit': amount,
                    'credit': 0.0,
                }),
                (0, 0, {
                    'account_id': capital_acc.id,
                    'partner_id': self.partner_id.id if self.partner_id else False,
                    'name': label,
                    'debit': 0.0,
                    'credit': amount,
                }),
            ],
        })
        move.action_post()

        tx = Tx.create({
            'member_id': self.id,
            'partner_id': self.partner_id.id if self.partner_id else False,
            'transaction_type': 'additional_capital',
            'contribution_category': 'for_profit',
            'entry_kind': 'deposit',
            'date': today,
            'amount': amount,
            'total_charged': amount,
            'currency_id': self.currency_id.id,
            'payment_method': 'profit_reinvestment',
            'external_reference': move.name,
            'reason': label,
            'state': 'paid',
        })

        movement = self.env['saami.profit.movement'].sudo().create({
            'member_id': self.id,
            'currency_id': self.currency_id.id,
            'date': today,
            'movement_type': 'reinvestment',
            'amount': -amount,
            'contribution_tx_id': tx.id,
            'move_id': move.id,
            'note': label,
        })
        return tx, movement

    def _compute_invoice_count(self):
        Move = self.env['account.move']
        for rec in self:
            if rec.partner_id:
                rec.invoice_count = Move.search_count([
                    ('partner_id', '=', rec.partner_id.id),
                    ('move_type', '=', 'out_invoice'),
                ])
            else:
                rec.invoice_count = 0

    def action_view_contributions(self):
        self.ensure_one()
        return {
            'name': _('Contribution Trackers'),
            'type': 'ir.actions.act_window',
            'res_model': 'saami.contribution.tracker',
            'view_mode': 'list,form',
            'domain': [('member_id', '=', self.id)],
            'context': {'default_member_id': self.id},
            'target': 'current',
        }

    def _action_view_category_contributions(self, category, title):
        self.ensure_one()
        return {
            'name': title,
            'type': 'ir.actions.act_window',
            'res_model': 'saami.contribution.transaction',
            'view_mode': 'list,form',
            'domain': [('member_id', '=', self.id), ('contribution_category', '=', category)],
            'context': {
                'default_member_id': self.id,
                'default_contribution_category': category,
                'search_default_filter_paid': 1,
            },
            'target': 'current',
        }

    def action_view_profit_contributions(self):
        return self._action_view_category_contributions('for_profit', _('Profit Contributions'))

    def action_view_charity_contributions(self):
        return self._action_view_category_contributions('for_charity', _('Charity Contributions'))

    def action_view_profit_allocations(self):
        self.ensure_one()
        return {
            'name': _('Profit Allocations'),
            'type': 'ir.actions.act_window',
            'res_model': 'saami.profit.distribution.line',
            'view_mode': 'list',
            'domain': [('member_id', '=', self.id), ('distribution_id.state', '=', 'allocated')],
            'target': 'current',
        }

    def action_view_invoices(self):
        self.ensure_one()
        return {
            'name': _('Invoices'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [('partner_id', '=', self.partner_id.id), ('move_type', '=', 'out_invoice')],
            'context': {
                'default_partner_id': self.partner_id.id,
                'default_move_type': 'out_invoice',
            },
            'target': 'current',
        }

    def action_view_user(self):
        self.ensure_one()
        if not self.user_id:
            return
        view = self.env.ref('base.view_users_form', raise_if_not_found=False)
        return {
            'name': _('User Account'),
            'type': 'ir.actions.act_window',
            'res_model': 'res.users',
            'views': [(view.id, 'form')] if view else [(False, 'form')],
            'res_id': self.user_id.id,
            'target': 'current',
        }

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('saami.member') or _('New')
        records = super().create(vals_list)
        # Ensure partner name is in sync if created
        for rec in records:
            if rec.partner_id and rec.full_name:
                rec.partner_id.name = rec.full_name
        return records

    def write(self, vals):
        res = super().write(vals)
        if any(f in vals for f in ['first_name', 'middle_name', 'last_name']):
            for rec in self:
                if rec.partner_id and rec.full_name:
                    rec.partner_id.name = rec.full_name
        return res

    def action_create_user(self):
        """Open user creation wizard for the member."""
        self.ensure_one()
        if self.user_id:
            raise ValidationError(_("This member already has a user account."))
        if not self.email:
            raise ValidationError(_("An email address is required to create a user account."))

        return {
            'name': _('Create Portal User'),
            'type': 'ir.actions.act_window',
            'res_model': 'saami.create.user.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_member_id': self.id,
                'default_partner_id': self.partner_id.id,
                'default_name': self.full_name,
                'default_login': self.email,
            }
        }

    def unlink(self):
        raise UserError(_("Members cannot be deleted. Please suspend the member instead."))

    def action_suspend(self):
        self.write({'state': 'suspended'})
        for rec in self:
            users = rec.user_id | (rec.partner_id.user_ids if rec.partner_id else self.env['res.users'])
            for user in users.sudo():
                user.saami_token_version = (user.saami_token_version or 1) + 1

    def action_activate(self):
        self.write({'state': 'active'})


class ResUsers(models.Model):
    _inherit = 'res.users'

    saami_token_version = fields.Integer(
        string='Saami Token Version',
        default=1,
        copy=False,
    )
    saami_email_verified = fields.Boolean(
        string='Saami Email Verified',
        default=False,
        copy=False,
    )
    saami_is_suspended = fields.Boolean(
        string='Saami Suspended',
        compute='_compute_saami_is_suspended',
    )

    def _compute_saami_is_suspended(self):
        Member = self.env['saami.member'].sudo()
        for user in self:
            if user.partner_id:
                user.saami_is_suspended = bool(Member.search_count([
                    ('partner_id', '=', user.partner_id.id),
                    ('state', '=', 'suspended'),
                ]))
            else:
                user.saami_is_suspended = False

    @api.model
    def _saami_sync_login_email(self, partner, new_email, extra_users=None):
        """Keep partner.email and linked user.login synchronized and unique."""
        clean_email = (new_email or '').strip().lower()
        if not clean_email:
            return
        if partner and (partner.email or '').strip().lower() != clean_email:
            partner.sudo().write({'email': clean_email})
        users = (partner.user_ids if partner else self.browse()) | (extra_users or self.browse())
        for user in users.sudo():
            if (user.login or '').strip().lower() != clean_email:
                duplicate = self.sudo().search([
                    ('login', '=ilike', clean_email),
                    ('id', '!=', user.id),
                ], limit=1)
                if duplicate:
                    raise ValidationError(_("A user account with email %s already exists.", clean_email))
                user.write({'login': clean_email})
