# -*- coding: utf-8 -*-
from odoo import http
from odoo.http import request
from odoo.addons.web.controllers.utils import ensure_db
from datetime import datetime
from dateutil.relativedelta import relativedelta


class SaamiDashboardController(http.Controller):

    @http.route("/saami/get_dashboard_metrics", type="json", auth="user")
    def get_dashboard_metrics(self, **kwargs):
        ensure_db()
        env = request.env

        start_date_str = kwargs.get("start_date")
        end_date_str = kwargs.get("end_date")

        try:
            start_date = datetime.strptime(start_date_str, "%Y-%m-%d").date() if start_date_str else (datetime.now().date() - relativedelta(months=6))
            end_date = datetime.strptime(end_date_str, "%Y-%m-%d").date() if end_date_str else datetime.now().date()
        except ValueError:
            start_date = datetime.now().date() - relativedelta(months=6)
            end_date = datetime.now().date()

        date_domain = [("date", ">=", start_date), ("date", "<=", end_date)]

        Member = env["saami.member"]
        Application = env["saami.member.application"]

        # Card 1: Active Members
        total_active_members = Member.search_count([("state", "=", "active")])

        # Card 2: Pending Applications (all uncompleted/active applications)
        pending_applications = Application.search_count([("state", "not in", ("approved", "rejected", "cancelled"))])

        # Cards 3-5: All-time & period totals via single indexed SQL aggregations (100k+ scale)
        env.cr.execute("""
            SELECT
                COALESCE(SUM(CASE WHEN contribution_category = 'for_profit' THEN amount ELSE 0.0 END), 0.0) AS all_for_profit,
                COALESCE(SUM(CASE WHEN contribution_category = 'for_charity' THEN amount ELSE 0.0 END), 0.0) AS all_for_charity,
                COALESCE(SUM(CASE WHEN contribution_category = 'for_profit' AND date >= %s AND date <= %s THEN amount ELSE 0.0 END), 0.0) AS period_for_profit,
                COALESCE(SUM(CASE WHEN transaction_type = 'registration_fee' AND date >= %s AND date <= %s THEN amount ELSE 0.0 END), 0.0) AS period_reg_fees
            FROM saami_contribution_transaction
            WHERE state = 'paid'
        """, (start_date, end_date, start_date, end_date))
        all_for_profit, all_for_charity, period_contributions, period_registration_fees = [
            round(float(v or 0.0), 2) for v in env.cr.fetchone()
        ]

        currency = env.company.currency_id.symbol or "$"

        # Contributed For-Profit capital by region in selected period (include all Somali regions, even with 0)
        somali_regions = env["res.country.state"].search([("country_id.code", "=", "SO")], order="name asc")
        region_totals = {r.name: 0.0 for r in somali_regions}
        env.cr.execute("""
            SELECT
                COALESCE(s.name, 'Unspecified') AS region_name,
                COALESCE(SUM(t.amount), 0.0) AS total_amount
            FROM saami_contribution_transaction t
            LEFT JOIN saami_member m ON m.id = t.member_id
            LEFT JOIN res_country_state s ON s.id = m.state_id
            WHERE t.state = 'paid'
              AND t.contribution_category = 'for_profit'
              AND t.date >= %s
              AND t.date <= %s
            GROUP BY s.name
        """, (start_date, end_date))
        for region_name, total_amt in env.cr.fetchall():
            region_totals[region_name] = region_totals.get(region_name, 0.0) + float(total_amt or 0.0)
        sorted_regions = sorted(region_totals.items(), key=lambda x: (-x[1], x[0]))

        return {
            "total_active_members": total_active_members,
            "pending_applications": pending_applications,
            "total_contributions": all_for_profit,
            "total_for_profit_capital": all_for_profit,
            "total_charity_contributions": all_for_charity,
            "period_contributions": period_contributions,
            "period_registration_fees": period_registration_fees,
            "currency": currency,
            "contributions_by_region": {
                "regions": [r[0] for r in sorted_regions],
                "amounts": [round(r[1], 2) for r in sorted_regions],
            },
        }
