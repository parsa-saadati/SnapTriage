"""The paid assessment must reserve the maximum before issuing a generation request."""

import unittest
from unittest.mock import Mock

import httpx

from scripts.assess import Budget, MODEL
from snaptriage.vision import ProviderError


class AssessmentBudget(unittest.TestCase):
    def test_generation_requires_available_reservation(self):
        body = {"generationConfig": {"maxOutputTokens": 2048}}
        budget = Budget()
        budget.original = Mock(return_value="ok")
        with httpx.Client(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"totalTokens": 1000})
            )
        ) as client:
            self.assertEqual(budget.generate(body, MODEL, "test", client, None), "ok")
            self.assertAlmostEqual(budget.reserved, 0.003322)
            budget.last_request = 0
            budget.reserved = 0.249
            with self.assertRaisesRegex(RuntimeError, "cost cap"):
                budget.generate(body, MODEL, "test", client, None)
            budget.original.assert_called_once()

    def test_token_service_failure_sends_no_generation(self):
        budget = Budget()
        budget.original = Mock()
        with httpx.Client(
            transport=httpx.MockTransport(lambda _: httpx.Response(503))
        ) as client:
            with self.assertRaises(ProviderError) as caught:
                budget.generate({}, MODEL, "test", client, None)
        self.assertTrue(caught.exception.retryable)
        self.assertEqual(budget.reserved, 0)
        budget.original.assert_not_called()
