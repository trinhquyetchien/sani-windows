import io
import json
import sys
import unittest
from unittest.mock import patch

from hotkeys import MOD_CONTROL, MOD_SHIFT, parse_hotkey
from translation import (
    LANGUAGES,
    list_ollama_models,
    preload_ollama_model,
    translate_gemini,
    translate_google,
    unload_ollama_models,
)


class Response(io.BytesIO):
    """Small context-manager response used to mock urllib."""


class WindowsProjectTests(unittest.TestCase):
    def test_parses_default_global_hotkey(self):
        self.assertEqual(
            parse_hotkey("Ctrl+Shift+Space"),
            (MOD_CONTROL | MOD_SHIFT, 0x20),
        )

    def test_rejects_hotkeys_without_modifiers(self):
        with self.assertRaisesRegex(ValueError, "modifier"):
            parse_hotkey("Space")

    def test_rejects_repeated_hotkey_modifier(self):
        with self.assertRaisesRegex(ValueError, "repeated"):
            parse_hotkey("Ctrl+Control+Space")

    def test_parses_google_translation_response(self):
        payload = [[["Xin ", "Hello"], ["chào", "world"]]]
        response = Response(json.dumps(payload).encode())
        with patch("urllib.request.urlopen", return_value=response):
            self.assertEqual(translate_google("Hello world", "vi"), "Xin chào")

    def test_gemini_returns_translations_for_supported_languages(self):
        expected = {code: f"translated {code}" for code, _name in LANGUAGES}
        payload = {
            "candidates": [
                {"content": {"parts": [{"text": json.dumps(expected)}]}}
            ]
        }
        with patch(
            "urllib.request.urlopen",
            return_value=Response(json.dumps(payload).encode()),
        ):
            result = translate_gemini("Hello", "test-key")
        self.assertEqual(result, expected)

    def test_lists_only_local_ollama_models(self):
        payload = {
            "models": [
                {"name": "gemma3:latest", "size": 1},
                {"name": "qwen3.5:cloud", "size": 0, "remote_model": "qwen3.5"},
            ]
        }
        with patch(
            "urllib.request.urlopen",
            return_value=Response(json.dumps(payload).encode()),
        ):
            self.assertEqual(
                list_ollama_models("http://ollama.local:11434"),
                ["gemma3:latest"],
            )

    def test_preloads_model_with_keep_alive(self):
        with patch(
            "urllib.request.urlopen",
            return_value=Response(json.dumps({"done": True}).encode()),
        ) as urlopen:
            preload_ollama_model("http://ollama.local:11434", "gemma3:latest")
        request = urlopen.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(payload["keep_alive"], "5m")
        self.assertEqual(payload["model"], "gemma3:latest")

    def test_unloads_every_running_model(self):
        responses = [
            Response(json.dumps({"models": [{"name": "gemma3:latest"}]}).encode()),
            Response(json.dumps({"done": True}).encode()),
        ]
        with patch("urllib.request.urlopen", side_effect=responses) as urlopen:
            unload_ollama_models("http://ollama.local:11434")
        self.assertEqual(urlopen.call_count, 2)
        request = urlopen.call_args.args[0]
        self.assertEqual(json.loads(request.data)["keep_alive"], 0)

    @unittest.skipUnless(sys.platform == "win32", "Windows-only UI imports")
    def test_windows_ui_imports(self):
        import windows_app

        self.assertTrue(callable(windows_app.main))


if __name__ == "__main__":
    unittest.main()
