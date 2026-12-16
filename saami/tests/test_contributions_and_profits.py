# -*- coding: utf-8 -*-
import time
from datetime import date
from odoo.tests.common import TransactionCase, tagged
from odoo.exceptions import UserError


@tagged('post_install', '-at_install', 'saami')
class TestContributionsAndProfits(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.currency = cls.env.company.currency_id

        # Configure ownership cap settings (placeholder = 100,000, pct = 2% -> 2,000 max per member)
        ICP = cls.env['ir.config_parameter'].sudo()
        ICP.set_param('saami.cap_fixed_amount', '100000.0')
        ICP.set_param('saami.cap_percentage', '2.0')

        # Ensure profit distribution accounting accounts & journal exist
        cls.equity_account = cls.env['account.account'].search([
            ('account_type', 'in', ('equity', 'equity_unaffected'))
        ], limit=1)
        if not cls.equity_account:
            cls.equity_account = cls.env['account.account'].create({
                'name': 'Test Retained Earnings',
                'code': '399900',
                'account_type': 'equity',
            })
        cls.payable_account = cls.env['account.account'].search([
            ('account_type', '=', 'liability_current')
        ], limit=1)
        if not cls.payable_account:
            cls.payable_account = cls.env['account.account'].create({
                'name': 'Test Member Profits Payable',
                'code': '299900',
                'account_type': 'liability_current',
            })
        cls.misc_journal = cls.env['account.journal'].search([('type', '=', 'general')], limit=1)
        if not cls.misc_journal:
            cls.misc_journal = cls.env['account.journal'].create({
                'name': 'Test Misc Journal',
                'code': 'TMISC',
                'type': 'general',
            })
        ICP.set_param('saami.profit_equity_account_id', str(cls.equity_account.id))
        ICP.set_param('saami.profit_payable_account_id', str(cls.payable_account.id))
        ICP.set_param('saami.profit_journal_id', str(cls.misc_journal.id))

        # Ensure income account exists on contribution & charity products
        cls.income_account = cls.env['account.account'].search([('account_type', '=', 'income')], limit=1)
        if not cls.income_account:
            cls.income_account = cls.env['account.account'].create({
                'name': 'Test Cooperative Income',
                'code': '499900',
                'account_type': 'income',
            })
        for purpose in ('contribution', 'charity'):
            sp = cls.env['saami.product'].search([('purpose', '=', purpose), ('is_active', '=', True)], limit=1)
            if sp and sp.product_id and not sp.product_id.property_account_income_id:
                sp.product_id.property_account_income_id = cls.income_account

        cls.country = cls.env.ref('base.so', raise_if_not_found=False) or cls.env['res.country'].search([], limit=1)

        # Create test partners & members
        cls.partner_a = cls.env['res.partner'].create({'name': 'Test Member A', 'phone': '252610000001'})
        cls.member_a = cls.env['saami.member'].create({
            'name': 'MEM-TEST-A',
            'partner_id': cls.partner_a.id,
            'first_name': 'Member',
            'middle_name': 'Test',
            'last_name': 'A',
            'mother_name': 'Mother A',
            'date_of_birth': date(1990, 1, 1),
            'gender': 'male',
            'country_id': cls.country.id,
            'state': 'active',
        })
        cls.partner_b = cls.env['res.partner'].create({'name': 'Test Member B', 'phone': '252610000002'})
        cls.member_b = cls.env['saami.member'].create({
            'name': 'MEM-TEST-B',
            'partner_id': cls.partner_b.id,
            'first_name': 'Member',
            'middle_name': 'Test',
            'last_name': 'B',
            'mother_name': 'Mother B',
            'date_of_birth': date(1992, 5, 15),
            'gender': 'female',
            'country_id': cls.country.id,
            'state': 'active',
        })

    def test_01_effective_date_and_immutability(self):
        Tx = self.env['saami.contribution.transaction'].sudo()
        tx_dec = Tx.create({
            'member_id': self.member_a.id,
            'transaction_type': 'monthly_contribution',
            'contribution_category': 'for_profit',
            'entry_kind': 'deposit',
            'date': date(2026, 12, 13),
            'amount': 100.0,
            'state': 'paid',
        })
        self.assertEqual(tx_dec.effective_date, date(2027, 1, 1))

        tx_nov = Tx.create({
            'member_id': self.member_a.id,
            'transaction_type': 'monthly_contribution',
            'contribution_category': 'for_profit',
            'entry_kind': 'deposit',
            'date': date(2026, 11, 27),
            'amount': 100.0,
            'state': 'paid',
        })
        self.assertEqual(tx_nov.effective_date, date(2026, 12, 1))

        tx_char = Tx.create({
            'member_id': self.member_a.id,
            'transaction_type': 'charity_contribution',
            'contribution_category': 'for_charity',
            'entry_kind': 'deposit',
            'date': date(2026, 12, 13),
            'amount': 50.0,
            'state': 'paid',
        })
        self.assertEqual(tx_char.effective_date, date(2026, 12, 13))

        with self.assertRaises(UserError):
            tx_dec.write({'amount': 999.0})
        with self.assertRaises(UserError):
            tx_dec.unlink()

    def test_02_dynamic_ownership_cap_and_charity_exemption(self):
        Tx = self.env['saami.contribution.transaction'].sudo()

        # Baseline: actual total_capital <= placeholder (100,000) -> 2% of 100,000 = 2,000
        status = Tx._compute_member_cap_status(self.member_a, lock=False)
        base_total = status['total_capital']
        self.assertEqual(status['active_mode'], 'placeholder')
        self.assertEqual(status['effective_capital'], 100000.0)
        self.assertEqual(status['max_allowed_additional'], 2000.0)

        with self.assertRaises(UserError):
            Tx._validate_for_profit_cap(self.member_a, 2001.0, lock=False)

        # Fund grows beyond placeholder (by 200,000); member A has 1,500 -> actual capital governs
        Tx.create({
            'member_id': self.member_a.id,
            'transaction_type': 'additional_capital',
            'contribution_category': 'for_profit',
            'entry_kind': 'deposit',
            'date': date(2025, 12, 15),
            'amount': 1500.0,
            'state': 'paid',
        })
        Tx.create({
            'member_id': self.member_b.id,
            'transaction_type': 'additional_capital',
            'contribution_category': 'for_profit',
            'entry_kind': 'deposit',
            'date': date(2025, 12, 15),
            'amount': 198500.0,
            'state': 'paid',
        })
        # Charity should NOT affect cap or for_profit_capital
        Tx.create({
            'member_id': self.member_a.id,
            'transaction_type': 'charity_contribution',
            'contribution_category': 'for_charity',
            'entry_kind': 'deposit',
            'date': date(2026, 1, 10),
            'amount': 50000.0,
            'state': 'paid',
        })

        expected_total = round(base_total + 200000.0, 2)
        expected_pct_remaining = round(((0.02 * expected_total) - 1500.0) / 0.98, 2)
        status2 = Tx._compute_member_cap_status(self.member_a, lock=False)
        self.assertEqual(status2['total_capital'], expected_total)
        self.assertEqual(status2['member_capital'], 1500.0)
        self.assertEqual(status2['active_mode'], 'actual')
        self.assertEqual(status2['effective_capital'], expected_total)
        self.assertAlmostEqual(status2['max_allowed_additional'], expected_pct_remaining, places=2)

    def test_03_processing_fee_fulfillment_for_profit_and_charity(self):
        provider = self.env['payment.provider'].sudo().search([('code', '=', 'waafipay')], limit=1)
        if not provider:
            self.skipTest("WaafiPay provider not installed in database.")
        provider.waafipay_processing_fee_percentage = 2.0
        if provider.state == 'disabled':
            provider.state = 'test'
        method = provider.payment_method_ids.filtered(lambda m: m.code == 'waafipay')[:1] or self.env.ref(
            'payment_waafipay.payment_method_waafipay', raise_if_not_found=False
        )
        if not method:
            self.skipTest("WaafiPay payment method not found.")

        # 1. For-Profit payment (base 100 + 2% fee = 102)
        pct, fee, total = provider._waafipay_compute_fee(100.0)
        self.assertEqual((pct, fee, total), (2.0, 2.0, 102.0))
        ptx_profit = self.env['payment.transaction'].sudo().create({
            'amount': total,
            'currency_id': self.currency.id,
            'provider_id': provider.id,
            'payment_method_id': method.id,
            'reference': 'TEST-PROFIT-FEE-001',
            'partner_id': self.partner_a.id,
            'saami_member_id': self.member_a.id,
            'saami_payment_purpose': 'monthly_contribution',
            'saami_contribution_category': 'for_profit',
            'saami_base_amount': 100.0,
            'saami_processing_fee_percentage': pct,
            'saami_processing_fee_amount': fee,
            'operation': 'offline',
        })
        ptx_profit._set_done()
        self.assertEqual(self.member_a.for_profit_capital, 100.0)

        # 2. For-Charity payment (base 50 + 2% fee = 51)
        pct_c, fee_c, total_c = provider._waafipay_compute_fee(50.0)
        ptx_charity = self.env['payment.transaction'].sudo().create({
            'amount': total_c,
            'currency_id': self.currency.id,
            'provider_id': provider.id,
            'payment_method_id': method.id,
            'reference': 'TEST-CHARITY-FEE-001',
            'partner_id': self.partner_a.id,
            'saami_member_id': self.member_a.id,
            'saami_payment_purpose': 'charity_contribution',
            'saami_contribution_category': 'for_charity',
            'saami_base_amount': 50.0,
            'saami_processing_fee_percentage': pct_c,
            'saami_processing_fee_amount': fee_c,
            'operation': 'offline',
        })
        ptx_charity._set_done()
        self.assertEqual(self.member_a.for_profit_capital, 100.0)
        self.assertEqual(self.member_a.charity_contributions_total, 50.0)

    def test_04_fifo_withdrawals_and_365_day_profit_distribution(self):
        Tx = self.env['saami.contribution.transaction'].sudo()
        # Member A: $100 effective 2026-01-01 -> 365 days = 36,500 points
        Tx.create({
            'member_id': self.member_a.id,
            'transaction_type': 'monthly_contribution',
            'contribution_category': 'for_profit',
            'entry_kind': 'deposit',
            'date': date(2025, 12, 20),
            'amount': 100.0,
            'state': 'paid',
        })
        # Member B: $600 effective 2026-02-01, withdraws $200 on 2026-09-01
        # $200 worked 2026-02-01..2026-08-31 (212 days) = 42,400 pts
        # $400 worked 2026-02-01..2026-12-31 (334 days) = 133,600 pts
        # Total B = 176,000 pts
        Tx.create({
            'member_id': self.member_b.id,
            'transaction_type': 'additional_capital',
            'contribution_category': 'for_profit',
            'entry_kind': 'deposit',
            'date': date(2026, 1, 15),
            'amount': 600.0,
            'state': 'paid',
        })
        Tx.create({
            'member_id': self.member_b.id,
            'transaction_type': 'additional_capital',
            'contribution_category': 'for_profit',
            'entry_kind': 'withdrawal',
            'date': date(2026, 9, 1),
            'effective_date': date(2026, 9, 1),
            'amount': -200.0,
            'reason': 'Partial withdrawal test',
            'state': 'paid',
        })

        dist = self.env['saami.profit.distribution'].create({
            'period_start': date(2026, 1, 1),
            'period_end': date(2026, 12, 31),
            'allocation_date': date(2026, 12, 31),
            'total_profit': 1000.0,
        })
        dist.action_load_and_compute()
        self.assertEqual(dist.total_points, 212500.0)
        line_a = dist.line_ids.filtered(lambda l: l.member_id == self.member_a)
        line_b = dist.line_ids.filtered(lambda l: l.member_id == self.member_b)
        self.assertEqual(line_a.points, 36500.0)
        self.assertEqual(line_b.points, 176000.0)
        self.assertAlmostEqual(sum(dist.line_ids.mapped('allocated_profit')), 1000.0, places=2)

        dist.action_allocate()
        self.assertEqual(dist.state, 'allocated')
        self.assertTrue(dist.move_id)
        self.assertEqual(dist.move_id.state, 'posted')
        self.assertAlmostEqual(sum(dist.move_id.line_ids.mapped('debit')), 1000.0, places=2)
        self.assertAlmostEqual(sum(dist.move_id.line_ids.mapped('credit')), 1000.0, places=2)
        self.assertAlmostEqual(self.member_a.total_profit_earned + self.member_b.total_profit_earned, 1000.0, places=2)
        self.assertAlmostEqual(self.member_a.profit_balance + self.member_b.profit_balance, 1000.0, places=2)

        # Reinvest $50 of Member A's profit balance
        avail_a = self.member_a.profit_balance
        self.assertGreater(avail_a, 50.0)
        tx_reinv, _mv = self.member_a.action_reinvest_profit_amount(50.0)
        self.assertEqual(tx_reinv.contribution_category, 'for_profit')
        self.assertEqual(tx_reinv.entry_kind, 'deposit')
        self.assertAlmostEqual(self.member_a.total_profit_reinvested, 50.0, places=2)
        self.assertAlmostEqual(self.member_a.profit_balance, round(avail_a - 50.0, 2), places=2)

        # Submit a withdrawal request for remaining balance of Member A
        rem_a = self.member_a.profit_balance
        payout_method = self.env['saami.payout.method'].sudo().search([('is_active', '=', True)], limit=1)
        if not payout_method:
            payout_method = self.env['saami.payout.method'].sudo().create({
                'name': 'Test Wallet',
                'code': 'test_wallet',
                'method_type': 'mobile_money',
            })
        req = self.env['saami.withdrawal.request'].sudo().create({
            'member_id': self.member_a.id,
            'amount': rem_a,
            'payout_method_id': payout_method.id,
            'account_holder': 'Member A',
            'account_number': '252610000001',
        })
        _b, reserved, available = self.env['saami.withdrawal.request'].sudo()._get_available_profit_balance(self.member_a)
        self.assertAlmostEqual(reserved, rem_a, places=2)
        self.assertEqual(available, 0.0)

        req.action_approve()
        self.assertEqual(req.state, 'approved')
        bank_journal = self.env['account.journal'].search([('type', 'in', ('bank', 'cash'))], limit=1)
        if bank_journal:
            wiz = self.env['saami.profit.payout.wizard'].create({
                'request_id': req.id,
                'journal_id': bank_journal.id,
            })
            wiz.action_confirm_payout()
            self.assertEqual(req.state, 'paid')
            self.assertEqual(self.member_a.profit_balance, 0.0)

    def test_05_100k_scale_sql_benchmark(self):
        """Synthetic 100,000-row benchmark verifying FIFO points & cap queries complete rapidly."""
        from psycopg2.extras import execute_values
        rows = [
            (
                f"BENCH-{i}",
                self.member_a.id if i % 2 == 0 else self.member_b.id,
                'monthly_contribution',
                'for_profit',
                'deposit',
                date(2026, 1, 15),
                date(2026, 2, 1),
                10.0,
                10.0,
                self.currency.id,
                'paid',
                self.env.uid,
                self.env.uid,
            )
            for i in range(100000)
        ]
        execute_values(
            self.env.cr,
            """
            INSERT INTO saami_contribution_transaction (
                name, member_id, transaction_type, contribution_category, entry_kind,
                date, effective_date, amount, total_charged, currency_id, state,
                create_uid, write_uid, create_date, write_date
            ) VALUES %s
            """,
            rows,
            template="(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())",
        )
        t0 = time.monotonic()
        cap_status = self.env['saami.contribution.transaction'].sudo()._compute_member_cap_status(self.member_a, lock=False)
        cap_elapsed = time.monotonic() - t0

        t1 = time.monotonic()
        pts = self.env['saami.contribution.transaction'].sudo()._compute_fifo_points_for_members(
            date(2026, 1, 1), date(2026, 12, 31)
        )
        pts_elapsed = time.monotonic() - t1

        self.assertGreater(cap_status['total_capital'], 0.0)
        self.assertTrue(pts)
        self.assertLess(cap_elapsed, 5.0)
        self.assertLess(pts_elapsed, 10.0)
