# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import UserError
import logging

_logger = logging.getLogger(__name__)


class PaymentTransaction(models.Model):
    _inherit = 'payment.transaction'

    saami_application_id = fields.Many2one(
        'saami.member.application',
        string='Saami Member Application',
        index=True,
    )
    saami_tracker_id = fields.Many2one(
        'saami.contribution.tracker',
        string='Saami Contribution Tracker',
        index=True,
    )
    saami_member_id = fields.Many2one(
        'saami.member',
        string='Saami Member',
        index=True,
    )
    saami_payment_purpose = fields.Selection([
        ('registration_fee', 'Registration Fee'),
        ('monthly_contribution', 'Monthly Capital Contribution'),
        ('charity_contribution', 'Charity Contribution'),
    ], string='Saami Purpose')
    saami_contribution_category = fields.Selection([
        ('for_profit', 'For Profit'),
        ('for_charity', 'For Charity'),
    ], string='Contribution Category')
    saami_fulfilled = fields.Boolean(
        string='Saami Fulfilled',
        default=False,
        copy=False,
    )
    saami_payer_phone = fields.Char(
        string='Saami Payer Phone',
        copy=False,
    )
    saami_base_amount = fields.Monetary(
        string='Base Amount',
        currency_field='currency_id',
        copy=False,
    )
    saami_processing_fee_percentage = fields.Float(
        string='Processing Fee (%)',
        digits=(5, 2),
        copy=False,
    )
    saami_processing_fee_amount = fields.Monetary(
        string='Processing Fee Amount',
        currency_field='currency_id',
        copy=False,
    )

    def _set_done(self, **kwargs):
        """
        Hook into payment.transaction success:
        1. If registration fee -> advance application to pending_approval and reconcile invoice.
        2. If monthly contribution -> record saami.contribution.transaction and update tracker.
        """
        _logger.info(
            "Saami _set_done triggered for tx %s (purpose=%s, amount=%s, provider=%s)",
            self.mapped('reference'),
            self.mapped('saami_payment_purpose'),
            self.mapped('amount'),
            self.mapped('provider_code'),
        )
        res = super()._set_done(**kwargs)
        self._process_saami_fulfillment()
        return res

    def _register_saami_invoice_payment(self, invoice, skip_saami_sync=False):
        """Register an invoice payment using the transaction's provider journal and method line."""
        self.ensure_one()
        if not invoice or invoice.payment_state not in ('not_paid', 'partial'):
            _logger.info(
                "Skipping payment registration for invoice %s (state=%s, payment_state=%s, residual=%s)",
                invoice.name if invoice else None,
                invoice.state if invoice else None,
                invoice.payment_state if invoice else None,
                invoice.amount_residual if invoice else None,
            )
            return self.env['account.payment']

        ctx = {
            'active_model': 'account.move',
            'active_ids': invoice.ids,
        }
        if skip_saami_sync:
            ctx['skip_saami_sync'] = True

        register_vals = {
            'amount': self.saami_base_amount or self.amount,
            'payment_date': fields.Date.context_today(self),
        }
        journal = self.provider_id.journal_id
        if journal:
            register_vals['journal_id'] = journal.id
            method_line = journal.inbound_payment_method_line_ids.filtered(
                lambda l: l.payment_provider_id == self.provider_id or l.code == self.provider_code
            )[:1]
            if method_line:
                register_vals['payment_method_line_id'] = method_line.id

        _logger.info(
            "Registering payment for invoice %s (tx=%s, journal=%s, method_line=%s, amount=%s)",
            invoice.name,
            self.reference,
            journal.name if journal else 'default',
            register_vals.get('payment_method_line_id', 'default'),
            self.amount,
        )
        payment_register = self.env['account.payment.register'].sudo().with_context(**ctx).create(register_vals)
        payments = payment_register._create_payments()
        if payments:
            self.sudo().write({
                'payment_id': payments[0].id,
                'is_post_processed': True,
            })
        invoice.invalidate_recordset(['payment_state', 'amount_residual'])
        _logger.info(
            "Payment registered for invoice %s: payments=%s, payment_state=%s, amount_residual=%s",
            invoice.name,
            payments.mapped('name'),
            invoice.payment_state,
            invoice.amount_residual,
        )
        return payments

    def _process_saami_fulfillment(self):
        for tx in self:
            if tx.saami_fulfilled:
                _logger.info("Skipping Saami fulfillment for tx %s: already fulfilled.", tx.reference)
                continue

            # Case 1: Registration Fee Payment
            if tx.saami_application_id:
                app = tx.saami_application_id
                _logger.info("Fulfilling Saami registration payment for application %s (tx=%s)", app.name, tx.reference)
                # Create a transaction record for auditing/receipt
                member = app.member_id or False
                base_amt = tx.saami_base_amount or tx.amount
                self.env['saami.contribution.transaction'].sudo().create({
                    'application_id': app.id,
                    'partner_id': app.partner_id.id if app.partner_id else False,
                    'member_id': member.id if member else False,
                    'transaction_type': 'registration_fee',
                    'date': fields.Date.context_today(tx),
                    'amount': base_amt,
                    'processing_fee_percentage': tx.saami_processing_fee_percentage or 0.0,
                    'processing_fee_amount': tx.saami_processing_fee_amount or 0.0,
                    'total_charged': tx.amount,
                    'currency_id': tx.currency_id.id,
                    'payment_method': tx.provider_code or 'online',
                    'payer_phone': tx.saami_payer_phone or (app.mobile if app else False),
                    'external_reference': tx.reference,
                    'invoice_id': app.invoice_id.id if app.invoice_id else False,
                    'state': 'paid',
                })
                # Auto-register payment to mark the registration invoice as paid/reconciled
                if app.invoice_id:
                    try:
                        tx._register_saami_invoice_payment(app.invoice_id)
                    except Exception as e:
                        _logger.warning("Could not auto-register payment for registration invoice %s: %s", app.invoice_id.name, e, exc_info=True)

                if app.invoice_id and app.invoice_id.payment_state in ('paid', 'in_payment') and app.invoice_id.amount_residual <= 0:
                    _logger.info("Registration fee paid in full for application %s (invoice %s state=%s, residual=%s); awaiting KYC submission.",
                                 app.name, app.invoice_id.name, app.invoice_id.payment_state, app.invoice_id.amount_residual)
                    if hasattr(app, 'with_delay'):
                        app.sudo().with_delay()._send_payment_received_email()
                    else:
                        app.sudo()._send_payment_received_email()
                elif app.invoice_id and app.invoice_id.amount_residual > 0:
                    _logger.warning(
                        "Application %s remains %s after payment (invoice %s payment_state=%s, amount_residual=%s)",
                        app.name, app.state, app.invoice_id.name, app.invoice_id.payment_state, app.invoice_id.amount_residual,
                    )
                    if hasattr(app, 'with_delay'):
                        app.sudo().with_delay()._send_partial_payment_received_email()
                    else:
                        app.sudo()._send_partial_payment_received_email()
                tx.saami_fulfilled = True
                tx.is_post_processed = True

            # Case 2 & 3: Capital Contribution (For Profit) or Charity Contribution (For Charity)
            elif tx.saami_tracker_id or tx.saami_payment_purpose in ('monthly_contribution', 'charity_contribution'):
                tracker = tx.saami_tracker_id
                member = tx.saami_member_id or (tracker.member_id if tracker else False)
                if not member:
                    raise UserError(_("Cannot fulfill Saami contribution transaction %s: no member linked.") % tx.reference)

                category = tx.saami_contribution_category
                if not category:
                    if tx.saami_payment_purpose == 'charity_contribution':
                        category = 'for_charity'
                    elif tx.saami_payment_purpose == 'monthly_contribution' or tracker:
                        category = 'for_profit'
                    else:
                        raise UserError(_("Cannot fulfill Saami contribution transaction %s: missing contribution category.") % tx.reference)

                tx._fulfill_saami_contribution(member=member, category=category, tracker=tracker)

    def _fulfill_saami_contribution(self, member, category, tracker=None):
        """Create/post invoice for base amount, record ledger line, and reconcile payment."""
        self.ensure_one()
        purpose = 'contribution' if category == 'for_profit' else 'charity'
        prod_config = self.env['saami.product'].sudo().search([
            ('purpose', '=', purpose),
            ('is_active', '=', True),
        ], limit=1)
        if not prod_config or not prod_config.product_id:
            raise UserError(_("No active Saami Product configured for purpose '%s'.") % purpose)

        base_amt = self.saami_base_amount or self.amount
        _logger.info(
            "Fulfilling Saami %s contribution for member %s (tx=%s, base=%s, total=%s)",
            category, member.name, self.reference, base_amt, self.amount,
        )

        # Look for existing open invoice on tracker (For-Profit only)
        invoice = False
        if tracker:
            invoice = tracker.invoice_ids.filtered(
                lambda inv: inv.state == 'posted' and inv.payment_state in ('not_paid', 'partial')
            )[:1]

        if not invoice:
            period_label = tracker.month_name if tracker else fields.Date.context_today(self).strftime('%B %Y')
            cat_label = 'Monthly Capital Contribution' if category == 'for_profit' else 'Charity Contribution'
            invoice_vals = {
                'move_type': 'out_invoice',
                'partner_id': member.partner_id.id,
                'invoice_date': fields.Date.context_today(self),
                'date': fields.Date.context_today(self),
                'ref': f"{cat_label} - {member.name} ({period_label}) - {self.reference}",
                'invoice_line_ids': [(0, 0, {
                    'product_id': prod_config.product_id.id,
                    'name': prod_config.description or f"{member.name} {cat_label} - {period_label}",
                    'quantity': 1.0,
                    'price_unit': base_amt,
                })],
            }
            invoice = self.env['account.move'].sudo().create(invoice_vals)
            invoice.action_post()
            self.invoice_ids = [(4, invoice.id)]
            if tracker:
                tracker.sudo().write({'invoice_ids': [(4, invoice.id)]})

        tx_type = 'monthly_contribution' if category == 'for_profit' else 'charity_contribution'
        tx_record = self.env['saami.contribution.transaction'].sudo().create({
            'member_id': member.id,
            'tracker_id': tracker.id if tracker else False,
            'transaction_type': tx_type,
            'contribution_category': category,
            'entry_kind': 'deposit',
            'date': fields.Date.context_today(self),
            'amount': base_amt,
            'processing_fee_percentage': self.saami_processing_fee_percentage or 0.0,
            'processing_fee_amount': self.saami_processing_fee_amount or 0.0,
            'total_charged': self.amount,
            'currency_id': self.currency_id.id,
            'payment_method': self.provider_code or 'online',
            'payer_phone': self.saami_payer_phone or (member.mobile if member else False),
            'external_reference': self.reference,
            'invoice_id': invoice.id if invoice else False,
            'state': 'paid',
        })

        if invoice:
            self._register_saami_invoice_payment(invoice, skip_saami_sync=True)

        if tracker:
            tracker._compute_actual_amount()
            tracker._compute_state()

        self.saami_fulfilled = True
        self.is_post_processed = True

        if hasattr(tx_record, 'with_delay'):
            tx_record.with_delay()._send_contribution_paid_email()
        else:
            tx_record._send_contribution_paid_email()

    def _post_process(self):
        """Prevent Odoo's post-process cron from creating a duplicate account.payment for fulfilled Saami txs."""
        already_fulfilled = self.filtered(lambda t: t.saami_fulfilled)
        if already_fulfilled:
            already_fulfilled.is_post_processed = True
        remaining = self - already_fulfilled
        if remaining:
            return super(PaymentTransaction, remaining)._post_process()
