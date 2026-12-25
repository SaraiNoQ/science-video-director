"""Offline tests for speech routing, credential prompts and WAV output."""
import base64
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import episode
import mimo
from story import compile_tracks, load, save


class MiMoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ep = self.root / "episodes" / "demo"
        with patch.dict(os.environ, {"MIMO_TTS_API_KEY": "", "MIMO_API_KEY": ""}):
            episode.initialize(self.root, "demo", "", example=True)
            self.data = compile_tracks(self.ep)
        self.payload = mimo.passage(self.ep, ["S1", "S2"])

    def test_script_scope_persists_and_blocks_recording(self):
        episode.dispatch(self.ep, scope="script")
        config = episode.dispatch(self.ep)
        self.assertEqual([j["stage"] for j in config["stages"]], ["story", "shots", "edit"])
        with patch("mimo.api_key") as key, patch("mimo.http.client.HTTPSConnection") as connect:
            with patch("sys.argv", ["mimo.py", str(self.ep), "S1", "--out", str(self.ep/"test.wav")]):
                with self.assertRaisesRegex(ValueError, "仅审稿"):
                    mimo.main()
            key.assert_not_called()
            connect.assert_not_called()
        episode.dispatch(self.ep, scope="full")
        self.assertEqual(self.payload, mimo.passage(self.ep, ["S1", "S2"]))
        config.pop("scope")
        save(self.ep / "dispatch.json", config)
        self.assertEqual(episode.dispatch(self.ep)["scope"], "full")

    def test_join_and_separate_captions(self):
        plan = load(self.ep / "plan.json")
        shots = plan["chapters"][0]["shots"]
        shots[1]["join_previous"] = True
        save(self.ep / "plan.json", plan)
        data = compile_tracks(self.ep)
        text = mimo.passage(self.ep, ["S1", "S2"])["messages"][1]["content"]
        self.assertEqual(text, "".join(s["spoken"] for s in data["shots"][:2]))
        self.assertEqual(len(load(self.ep / "build/captions.json")), len(data["shots"]))
        self.assertTrue((self.ep / "build/narration.md").read_text().startswith(shots[0]["line"] + shots[1]["line"]))
        shots[0]["join_previous"] = True
        save(self.ep / "plan.json", plan)
        with self.assertRaisesRegex(ValueError, "join_previous"):
            compile_tracks(self.ep)

    def test_prefer_tts_key(self):
        with patch.dict(os.environ, {"MIMO_TTS_API_KEY": " preferred ", "MIMO_API_KEY": "old"}):
            self.assertEqual(mimo.api_key(), "preferred")

    def test_writing_lesson(self):
        path = self.ep / "confirmed.json"
        lesson = {"kind": "writing", "anchor": "S2", "verified": True,
                  "observation": "动作已交代结果", "action": "试删末句复述"}
        save(path, [lesson])
        self.assertEqual(episode.learn(self.ep, path)["added"], 1)
        self.assertEqual(episode.learn(self.ep, path)["added"], 0)
        episode.initialize(self.root, "next", "", example=True, scope="script")
        self.assertEqual(load(self.root / "episodes/next/prior.json")[0]["action"], lesson["action"])

    def test_defaults_and_overrides(self):
        config = load(self.ep / "dispatch.json")
        self.assertEqual(config["voice"], "mimo-v2-5-tts")
        speech = next(s for s in config["stages"] if s["stage"] == "speech")
        self.assertEqual(speech["source"], "provider")
        self.assertIn("MIMO_API_KEY", speech["task"])
        self.assertEqual(self.payload["audio"], {"voice": "茉莉", "format": "wav"})
        self.assertEqual(self.payload["messages"][1]["content"],
                         "\n".join(s["spoken"] for s in self.data["shots"][:2]))
        for route in ("silent", "existing", "sound", "ttscn"):
            episode.dispatch(self.ep, voice=route)
            self.assertEqual(episode.dispatch(self.ep)["voice"], route)
            with self.assertRaises(ValueError):
                mimo.passage(self.ep, ["S1"])

    def test_channel_and_old_style(self):
        style = load(self.root / "style.json")
        style["voice"]["route"] = "existing"
        save(self.root / "style.json", style)
        episode.initialize(self.root, "next", "", example=True)
        self.assertEqual(load(self.root / "episodes/next/dispatch.json")["voice"], "existing")
        del style["voice"]["route"]
        style["voice"]["speaker"] = "按当期要求沿用声音，首期选定后记录可复用的非敏感标识。"
        save(self.root / "style.json", style)
        episode.initialize(self.root, "legacy", "", example=True)
        ep = self.root / "episodes/legacy"
        compile_tracks(ep)
        self.assertEqual(mimo.passage(ep, ["S1"])["audio"]["voice"], "茉莉")

    @patch.dict(os.environ, {"MIMO_TTS_API_KEY": "", "MIMO_API_KEY": "  "})
    @patch("mimo.http.client.HTTPSConnection")
    def test_no_key(self, connect):
        with patch("sys.stdin.isatty", return_value=False):
            with self.assertRaisesRegex(ValueError, "MIMO_API_KEY"):
                mimo.synthesize(self.payload)
        connect.assert_not_called()
        with patch("sys.stdin.isatty", return_value=True), patch("getpass.getpass", return_value="test"):
            self.assertEqual(mimo.api_key(), "test")

    @patch.dict(os.environ, {"MIMO_TTS_API_KEY": "", "MIMO_API_KEY": "offline-test-only"})
    @patch("mimo.http.client.HTTPSConnection")
    def test_cloud_request(self, connect):
        response = connect.return_value.getresponse.return_value
        response.status = 401
        with self.assertRaisesRegex(ValueError, "鉴权失败"):
            mimo.synthesize(self.payload)
        response.status = 200
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setparams((1, 2, 24000, 0, "NONE", ""))
            w.writeframes(bytes(48000))
        encoded = base64.b64encode(buf.getvalue()).decode()
        choice = {"finish_reason": "stop", "message": {"audio": {"data": encoded}}}
        response.read.return_value = json.dumps({"choices": [choice]}).encode()
        out = self.ep / "audio/test.wav"
        with patch("sys.argv", ["mimo.py", str(self.ep), "S1", "S2", "--out", str(out)]):
            mimo.main()
            self.assertEqual(out.read_bytes(), buf.getvalue())
            with self.assertRaises(ValueError):
                mimo.main()
        self.assertEqual(connect.call_count, 2)
        method, path, body, headers = connect.return_value.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1/chat/completions"))
        self.assertEqual(headers["api-key"], "offline-test-only")
        self.assertEqual(json.loads(body), self.payload)
        for file in self.ep.rglob("*"):
            if file.is_file():
                self.assertNotIn(b"offline-test-only", file.read_bytes())
        choice["finish_reason"] = "length"
        response.read.return_value = json.dumps({"choices": [choice]}).encode()
        with self.assertRaises(ValueError):
            mimo.synthesize(self.payload)

    def test_bad_selection_and_stale_build(self):
        with self.assertRaises(ValueError):
            mimo.passage(self.ep, ["S1", "S3"])
        style = load(self.ep / "style.json")
        style["voice"]["speaker"] = "其他音色"
        save(self.ep / "style.json", style)
        with self.assertRaisesRegex(ValueError, "build"):
            mimo.passage(self.ep, ["S1"])


if __name__ == "__main__":
    unittest.main()
