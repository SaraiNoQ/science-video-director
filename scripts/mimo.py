"""Render a selected passage of a compiled episode with MiMo cloud TTS."""
import argparse
import base64
import getpass
import http.client
import io
import json
import os
import sys
import warnings
import wave
from pathlib import Path

from routing import DEFAULT_VOICE
from story import compile_tracks, load, paragraphs


def api_key():
    key = os.environ.get("MIMO_TTS_API_KEY", "").strip() or os.environ.get("MIMO_API_KEY", "").strip()
    if not key and sys.stdin.isatty():
        # Refuse getpass's fallback to echoed input.
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                key = getpass.getpass("MiMo TTS API Key（隐藏输入）: ").strip()
            except (getpass.GetPassWarning, EOFError):
                pass
    if not key:
        raise ValueError("请用户安全配置 MIMO_TTS_API_KEY 或 MIMO_API_KEY 后再配音。")
    if not key.isascii() or not key.isprintable():
        raise ValueError("请检查 MiMo 密钥的格式。")
    return key


def passage(ep, ids):
    config = load(ep / "dispatch.json")
    if config.get("scope", "full") != "full":
        raise ValueError("当前仅审稿。确认开做后用 route --scope full 切换。")
    if config["voice"] != DEFAULT_VOICE:
        raise ValueError("当前单集未选择 MiMo，不调用配音接口。")
    data = compile_tracks(ep, write=False)
    if load(ep / "build/timeline.json")["revision"] != data["revision"]:
        raise ValueError("源稿有变，请重新 build 后确认口播。")
    shots = data["shots"]
    start = next((i for i, s in enumerate(shots) if s["id"] == ids[0]), None)
    if start is None or [s["id"] for s in shots[start:start + len(ids)]] != ids:
        raise ValueError("请选择按顺序相邻的有效镜头。")
    voice = data["style"]["voice"]
    speaker = voice["speaker"].strip()
    if speaker == "按当期要求沿用声音，首期选定后记录可复用的非敏感标识。":
        speaker = "茉莉"  # Legacy channel template.
    text = "\n".join(paragraphs(shots[start:start + len(ids)], "spoken"))
    return {
        "model": "mimo-v2.5-tts",
        "audio": {"voice": speaker, "format": "wav"},
        "messages": [
            {"role": "user", "content": voice["direction"]},
            {"role": "assistant", "content": text},
        ],
    }


def synthesize(payload):
    key = api_key()
    conn = http.client.HTTPSConnection("api.xiaomimimo.com", timeout=230)
    try:
        conn.request("POST", "/v1/chat/completions", json.dumps(payload).encode(),
                     {"Content-Type": "application/json", "api-key": key})
        response = conn.getresponse()
        if response.status in (401, 403):
            raise ValueError("MiMo 鉴权失败，请用户检查 MiMo 密钥和服务权限。")
        if response.status != 200:
            raise ValueError(f"MiMo 返回 HTTP {response.status}，暂停配音。")
        raw = response.read()
    except (OSError, http.client.HTTPException):
        raise ValueError("MiMo 连接异常，请检查请求状态后再决定是否重试。") from None
    finally:
        conn.close()
    try:
        choice = json.loads(raw)["choices"][0]
        if choice.get("finish_reason") != "stop":
            raise ValueError
        audio = base64.b64decode(choice["message"]["audio"]["data"], validate=True)
        with wave.open(io.BytesIO(audio)) as wav:
            n = wav.getnframes()
            if not n or len(wav.readframes(n)) != n * wav.getnchannels() * wav.getsampwidth():
                raise ValueError
            return audio, n / wav.getframerate()
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, EOFError, wave.Error):
        raise ValueError("MiMo 未返回完整 WAV，请检查分段和合成状态。") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("episode", type=Path)
    parser.add_argument("shots", nargs="+", help="连续镜头 ID，按分镜顺序指定")
    parser.add_argument("--out", type=Path, required=True, help="新的 WAV 文件路径")
    args = parser.parse_args()
    if args.out.suffix.lower() != ".wav" or args.out.exists() or args.out.is_symlink():
        raise ValueError("请指定未使用的 .wav 文件名。")
    payload = passage(args.episode, args.shots)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    audio, duration = synthesize(payload)
    with args.out.open("xb") as out:
        out.write(audio)
    print(f"{args.out}  {duration:.3f} s")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(str(exc))
