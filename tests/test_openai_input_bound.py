"""Provider input caps are distinct from aggregate context and output limits."""
import unittest

from open_ai_intelligence_hub.catalog import load_snapshot, quote


class OpenAIInputBoundTest(unittest.TestCase):
    def test_sol_and_astra_stop_at_provider_maximum_input(self):
        snapshot = load_snapshot()
        for model, estimate in (("gpt-6.2-sol", "5.608"), ("gpt-6.2-astra", "22.432")):
            with self.subTest(model=model):
                self.assertEqual(quote(snapshot, model, 922000, 128000)["estimated_usd"], estimate)
                for output in (0, 1):
                    with self.assertRaisesRegex(ValueError, "no verified rate"):
                        quote(snapshot, model, 922001, output)
                with self.assertRaisesRegex(ValueError, "limits"):
                    quote(snapshot, model, 922000, 128001)
