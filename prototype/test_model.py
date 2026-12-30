"""Checks of the spec's rules and arithmetic on the real data. Run: python -m unittest"""
import unittest
from dataclasses import replace
from pathlib import Path

from model import (data_cost, evaluate, filter_reason, language_factor, load_inputs, pick,
                   sanity_checks, tool_cost)

TASKS, CATALOGUE, SCENARIOS, SETTINGS, FLAGS = load_inputs(Path(__file__).parent / "data")
TOOLS = {t.id: t for t in CATALOGUE}
S = {(s.business, s.country): s for s in SCENARIOS}


class CostTests(unittest.TestCase):
    def test_official_local_price_has_no_fx_markup(self):
        s = S["trader", "TZ"]
        self.assertAlmostEqual(tool_cost(TOOLS["google_ai_plus"], s), 12500 * 1.18)

    def test_usd_price_by_virtual_card(self):
        s = S["trader", "UG"]
        self.assertAlmostEqual(tool_cost(TOOLS["google_ai_plus"], s), 4.99 * 4320 * 1.18 * 1.05)

    def test_vat_case_off(self):
        s = replace(S["trader", "UG"], vat=1.0)
        self.assertAlmostEqual(tool_cost(TOOLS["chatgpt_plus"], s), 20 * 4320 * 1.05)

    def test_free_tool_costs_nothing(self):
        self.assertEqual(tool_cost(TOOLS["chatgpt_free"], S["trader", "TZ"]), 0)

    def test_data_charged_once_per_set(self):
        s = S["trader", "TZ"]
        one = data_cost((TOOLS["chatgpt_free"],), s)
        two = data_cost((TOOLS["chatgpt_free"], TOOLS["canva_free"]), s)
        self.assertAlmostEqual(one, 20 * 3 / 1000 * 2100)
        self.assertAlmostEqual(one, two)

    def test_ussd_uses_no_data(self):
        self.assertEqual(data_cost((TOOLS["m_kilimo"],), S["smallholder", "TZ"]), 0)


class FilterTests(unittest.TestCase):
    def test_basic_phone_drops_apps(self):
        self.assertEqual(filter_reason(TOOLS["chatgpt_free"], S["smallholder", "TZ"]), "needs a smartphone")

    def test_whatsapp_blocked(self):
        s = replace(S["trader", "UG"], whatsapp=False)
        self.assertEqual(filter_reason(TOOLS["whatsapp_business"], s), "WhatsApp is blocked")

    def test_paid_needs_card(self):
        s = replace(S["trader", "TZ"], card="none")
        self.assertIsNotNone(filter_reason(TOOLS["google_ai_plus"], s))
        self.assertIsNone(filter_reason(TOOLS["chatgpt_free"], s))

    def test_not_available(self):
        self.assertIn("not available", filter_reason(TOOLS["sunbird"], S["trader", "TZ"]))

    def test_language_without_english_fallback(self):
        s = replace(S["smallholder", "UG"], phone="smartphone")  # Luganda only
        self.assertIsNotNone(filter_reason(TOOLS["chatgpt_free"], s))

    def test_language_factors(self):
        self.assertAlmostEqual(language_factor(TOOLS["chatgpt_free"], S["trader", "TZ"])[0], 0.96)
        self.assertAlmostEqual(language_factor(TOOLS["gemini_free"], S["trader", "TZ"])[0], 0.95)
        # Meta AI: own factor 0.91, halved because its Kiswahili support is only partial
        self.assertAlmostEqual(language_factor(TOOLS["meta_ai_whatsapp"], S["trader", "TZ"])[0], 0.91 * 0.5)
        self.assertAlmostEqual(language_factor(TOOLS["chatgpt_free"], S["trader", "UG"])[0], 0.60)
        self.assertAlmostEqual(language_factor(TOOLS["sunbird"], S["trader", "UG"])[0], 1.00)


class ScoreTests(unittest.TestCase):
    def test_no_double_counting(self):
        s = S["trader", "TZ"]
        one = evaluate((TOOLS["chatgpt_free"],), s, {})
        two = evaluate((TOOLS["chatgpt_free"], TOOLS["gemini_free"]), s, {})
        self.assertAlmostEqual(one.score, two.score)

    def test_hand_computed_score(self):
        # TZ trader, ChatGPT Free + WhatsApp Business + Canva Free:
        # T1 3x1 + T2 3x0.5x0.96 + T3 2x0.5 + T4 2x0.5x0.96 + T5 1x1 = 7.40 of 11
        s = S["trader", "TZ"]
        p = evaluate((TOOLS["chatgpt_free"], TOOLS["whatsapp_business"], TOOLS["canva_free"]), s, {})
        self.assertAlmostEqual(p.score, 3 + 3 * 0.5 * 0.96 + 2 * 0.5 + 2 * 0.5 * 0.96 + 1)
        self.assertAlmostEqual(p.share, p.score / 11)


class PickTests(unittest.TestCase):
    def test_within_budget(self):
        for s in SCENARIOS:
            p = pick(s, CATALOGUE)
            self.assertLessEqual(sum(p.tool_costs), s.budget + 1e-6)
            self.assertLessEqual(len(p.tools), 3)

    def test_heavy_use_makes_paid_tier_win(self):
        p = pick(replace(S["trader", "TZ"], heavy_use=True), CATALOGUE)
        self.assertTrue(any(c > 0 for c in p.tool_costs), p.names)

    def test_google_refuses_virtual_card(self):
        s = S["trader", "TZ"]
        self.assertIn("virtual", filter_reason(TOOLS["google_ai_plus"], replace(s, card="virtual")))
        self.assertIsNone(filter_reason(TOOLS["google_ai_plus"], replace(s, card="bank")))

    def test_mobile_money_price_has_no_fx_markup(self):
        self.assertAlmostEqual(tool_cost(TOOLS["ezyagric_kaezy"], S["trader", "UG"]), 5000 * 1.18)

    def test_reported_set_is_listed_with_its_ties(self):
        p = pick(S["trader", "TZ"], CATALOGUE)
        for tie in p.ties:
            q = evaluate(tie, p.scenario, {})
            self.assertLessEqual(abs(q.score - p.score), p.scenario.score_tolerance + 1e-9)
            self.assertAlmostEqual(q.cost, p.cost)

    def test_strict_rule_with_zero_tolerance(self):
        # Google AI Pro's 0.97 beats the free chatbots' 0.95-0.96 only under the strict rule
        s = replace(S["trader", "TZ"], card="bank", budget=100_000, score_tolerance=0)
        self.assertIn("google_ai_pro", pick(s, CATALOGUE).ids)
        self.assertNotIn("google_ai_pro", pick(replace(s, score_tolerance=0.1), CATALOGUE).ids)


class SanityChecks(unittest.TestCase):
    def test_spec_section_11(self):
        for name, ok, detail in sanity_checks(CATALOGUE, SCENARIOS):
            with self.subTest(name):
                self.assertTrue(ok, detail)


if __name__ == "__main__":
    unittest.main()
