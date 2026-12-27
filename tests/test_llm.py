"""Phase 4 TDD tests: Gemini key header & redaction (T4.1) and search term sources (T4.2)."""

import json
import os
import tempfile
import unittest
from unittest import mock

import requests

from src.api import filter_history_for_avoid
from src.search import engine as engine_module
from src.search import llm, locale, profiles


class LlmSecurityAndValidationTests(unittest.TestCase):
    def test_ac61_gemini_key_in_header_not_url_or_log_on_network_error(self):
        secret = "FAKE_GEMINI_SECRET_KEY_9999"
        logs = []
        captured = {}

        def fake_post(url, headers=None, params=None, json=None, timeout=None):
            captured["url"] = url
            captured["headers"] = headers or {}
            captured["params"] = params or {}
            raise requests.ConnectionError(f"Failed to connect to {url}?key={secret}")

        with mock.patch("src.search.llm.requests.post", side_effect=fake_post):
            res = llm.generate_queries(
                5, "en-US", provider="gemini", api_key=secret, logger=logs.append
            )
        self.assertEqual([], res)
        self.assertEqual(secret, captured["headers"].get("x-goog-api-key"))
        self.assertNotIn("key", captured["params"])
        self.assertNotIn(secret, captured["url"])
        self.assertFalse(any(secret in m for m in logs), logs)

    def test_ac62_gemini_key_redacted_from_error_body(self):
        secret = "FAKE_GEMINI_BODY_KEY_8888"
        logs = []
        resp = mock.Mock()
        resp.status_code = 400
        resp.text = f"API key not valid: {secret}"
        with mock.patch("src.search.llm.requests.post", return_value=resp):
            res = llm.generate_queries(
                3, "en-US", provider="gemini", api_key=secret, logger=logs.append
            )
        self.assertEqual([], res)
        self.assertFalse(any(secret in m for m in logs), logs)
        self.assertTrue(any("[redacted]" in m for m in logs), logs)

    def test_ac63_gemini_list_models_key_in_header_and_redacted(self):
        secret = "FAKE_GEMINI_LIST_KEY_7777"
        logs = []
        captured = {}

        def fake_get(url, headers=None, params=None, timeout=None):
            captured["headers"] = headers or {}
            captured["params"] = params or {}
            raise requests.Timeout(f"timeout {url}?key={secret}")

        with mock.patch("src.search.llm.requests.get", side_effect=fake_get):
            out = llm.list_models("gemini", secret, logger=logs.append)
        self.assertFalse(out["ok"])
        self.assertEqual(secret, captured["headers"].get("x-goog-api-key"))
        self.assertNotIn("key", captured["params"])
        self.assertFalse(any(secret in m for m in logs), logs)

    def test_ac64_blank_base_url_or_model_rejected_without_request(self):
        logs = []
        with mock.patch("src.search.llm.requests.post") as mock_post:
            r1 = llm.generate_queries(
                3,
                "en-US",
                provider="openai-compatible",
                base_url="   ",
                model="my-model",
                api_key="sk-test",
                logger=logs.append,
            )
            r2 = llm.generate_queries(
                3,
                "en-US",
                provider="openai-compatible",
                base_url="https://example.local/v1",
                model="   ",
                api_key="sk-test",
                logger=logs.append,
            )
        self.assertEqual([], r1)
        self.assertEqual([], r2)
        mock_post.assert_not_called()
        self.assertTrue(len(logs) >= 2)

    def test_ac65_whitespace_api_key_treated_as_empty_and_stripped(self):
        with mock.patch("src.search.llm.requests.post") as mock_post:
            res = llm.generate_queries(3, "en-US", provider="openai", api_key="   \t ")
        self.assertEqual([], res)
        mock_post.assert_not_called()

        captured = {}

        def fake_post(url, headers=None, json=None, timeout=None):
            captured["headers"] = headers or {}
            r = mock.Mock()
            r.status_code = 200
            r.json.return_value = {"choices": [{"message": {"content": '["a","b"]'}}]}
            return r

        with mock.patch("src.search.llm.requests.post", side_effect=fake_post):
            llm.generate_queries(2, "en-US", provider="openai", api_key="  sk-abc  ")
        self.assertEqual("Bearer sk-abc", captured["headers"].get("Authorization"))

    def test_ac66_normalize_base_url_keeps_versioned_paths(self):
        self.assertEqual(
            "https://generativelanguage.googleapis.com/v1beta/openai",
            llm._normalize_base_url(
                "https://generativelanguage.googleapis.com/v1beta/openai/"
            ),
        )
        self.assertEqual(
            "https://proxy.local/api/v4",
            llm._normalize_base_url("https://proxy.local/api/v4"),
        )
        self.assertEqual(
            "https://proxy.local/v1",
            llm._normalize_base_url("https://proxy.local"),
        )

    def test_ac70c_extract_queries_handles_brackets_in_prose(self):
        text = 'Here are queries [en-US]: ["alpha beta", "gamma delta", "epsilon"]'
        self.assertEqual(
            ["alpha beta", "gamma delta", "epsilon"],
            llm._extract_queries(text, 5),
        )

    def test_ac70d_list_models_handles_text_created_value(self):
        resp = mock.Mock()
        resp.status_code = 200
        resp.json.return_value = {
            "data": [
                {"id": "gpt-4o-mini", "created": "2026-01-01T00:00:00Z"},
                {"id": "gpt-4.1-mini", "created": 1700000000},
            ]
        }
        with mock.patch("src.search.llm.requests.get", return_value=resp):
            out = llm.list_models("openai", "sk-test")
        self.assertTrue(out["ok"])
        self.assertEqual(2, len(out["models"]))


class SearchTermSourcesTests(unittest.TestCase):
    def test_ac67_one_bad_profile_does_not_drop_the_rest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "profiles.json")
            data = {
                "profiles": [
                    {
                        "id": "good",
                        "name": "Good",
                        "interests": [{"name": "Tech", "queries": ["python tips"]}],
                    },
                    {
                        "id": "bad",
                        "name": "Bad",
                        "interests": [{"name": "Oops", "topics": "not-a-list"}],
                    },
                ]
            }
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
            profiles._cache.pop(path, None)
            loaded = profiles.load_profiles(path)
            self.assertEqual(["good"], [p["id"] for p in loaded])

    def test_ac68_locked_profile_file_is_retried_next_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "profiles.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "profiles": [
                            {
                                "id": "ok",
                                "name": "OK",
                                "interests": [
                                    {"name": "Art", "queries": ["watercolor"]}
                                ],
                            }
                        ]
                    },
                    f,
                )
            profiles._cache.pop(path, None)
            with mock.patch("builtins.open", side_effect=PermissionError("locked")):
                self.assertEqual([], profiles.load_profiles(path))
            loaded = profiles.load_profiles(path)
            self.assertEqual(["ok"], [p["id"] for p in loaded])

    def test_ac69_bad_queries_json_does_not_raise(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "queries.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write("{broken json")
            eng = engine_module.SearchEngine()
            self.assertEqual([], eng.load_queries_from_json(path, 5))

    def test_ac70a_locale_preserves_script_and_region(self):
        self.assertEqual("zh-Hans-CN", locale._normalize("zh-Hans-CN"))
        self.assertEqual("sr-Latn-RS", locale._normalize("sr-Latn-RS"))
        self.assertEqual("fr-FR", locale._normalize("fr_FR.UTF-8"))
        self.assertEqual("en", locale._normalize("EN"))

    def test_ac70b_filter_history_for_avoid_excludes_markers_and_keeps_statusless(self):
        rows = [
            {"query": "First Setup Completed", "status": "Success"},
            {"query": "N/A", "status": "Success"},
            {"query": "failed query", "status": "[ERROR] Search box not found"},
            {"query": "normal query", "status": "Success"},
            {"query": "legacy row without status"},
        ]
        self.assertEqual(
            ["normal query", "legacy row without status"],
            filter_history_for_avoid(rows),
        )


if __name__ == "__main__":
    unittest.main()
