# -*- coding: utf-8 -*-
"""
MiniMax T2A v2 API 一键配音 + 静音停顿精准检测脚本
用法：
  python scripts/tts_minimax.py --text-file <带停顿标签的定稿.txt> --out-dir <project_dir> [--voice warm_male]
  或对已有本地 MP3 仅执行静音停顿分析：
  python scripts/tts_minimax.py --analyze-only <existing.mp3> --out-dir <project_dir>

环境变量：
  MINIMAX_API_KEY   必填（调用 API 时）
  MINIMAX_GROUP_ID  可选（旧版接口需要时自动附加到查询参数）
  MINIMAX_API_HOST  可选（默认 https://api.minimaxi.com，海外可用 https://api.minimax.io）
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
VOICES_CFG = SKILL_DIR / "config" / "voices.json"


def load_dotenv_candidates(out_dir: Path | None = None):
    candidates = [Path.cwd() / ".env", SKILL_DIR / ".env"]
    if out_dir:
        candidates.insert(0, out_dir / ".env")
        candidates.insert(1, out_dir.parent / ".env")
    for env_path in candidates:
        if not env_path.is_file():
            continue
        for raw in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and v and not os.environ.get(k):
                os.environ[k] = v


def load_voice_cfg(voice_key: str) -> dict:
    data = json.loads(VOICES_CFG.read_text(encoding="utf-8"))
    voices = data.get("voices", {})
    if voice_key in voices:
        return voices[voice_key]
    # Allow passing a raw MiniMax voice_id directly
    return {
        "voice_id": voice_key,
        "model": data.get("default_model", "speech-2.8-hd"),
        "speed": 1.0,
        "vol": 1.0,
        "pitch": 0,
    }


def synthesize_minimax(text: str, voice_cfg: dict, out_mp3: Path):
    load_dotenv_candidates(out_mp3.parent)
    api_key = os.environ.get("MINIMAX_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "未检测到环境变量 MINIMAX_API_KEY。请先设置 MINIMAX_API_KEY，"
            "或使用 --analyze-only <本地MP3路径> 接续网页端导出的配音。"
        )
    host = os.environ.get("MINIMAX_API_HOST", "https://api.minimaxi.com").rstrip("/")
    group_id = os.environ.get("MINIMAX_GROUP_ID", "").strip()
    url = f"{host}/v1/t2a_v2"
    if group_id:
        url += f"?GroupId={urllib.parse.quote(group_id)}"

    payload = {
        "model": voice_cfg.get("model", "speech-2.8-hd"),
        "text": text,
        "stream": False,
        "language_boost": "Chinese",
        "output_format": "hex",
        "voice_setting": {
            "voice_id": voice_cfg["voice_id"],
            "speed": voice_cfg.get("speed", 1.0),
            "vol": voice_cfg.get("vol", 1.0),
            "pitch": voice_cfg.get("pitch", 0),
        },
        "audio_setting": {
            "sample_rate": 44100,
            "bitrate": 128000,
            "format": "mp3",
            "channel": 1,
        },
    }

    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"MiniMax API HTTP {e.code}: {err_body}") from e

    base_resp = body.get("base_resp", {})
    if base_resp.get("status_code", 0) != 0:
        raise RuntimeError(f"MiniMax API Error: {base_resp}")

    audio_hex = body.get("data", {}).get("audio")
    if not audio_hex:
        raise RuntimeError(f"MiniMax API 未返回音频数据: {list(body.keys())}")

    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    out_mp3.write_bytes(bytes.fromhex(audio_hex))
    print(f"[OK] MiniMax 音频已保存: {out_mp3}")


def analyze_audio(mp3_path: Path, out_dir: Path) -> dict:
    build_dir = out_dir / "制作"
    build_dir.mkdir(parents=True, exist_ok=True)
    wav_16k = build_dir / "对时.wav"

    dur_raw = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(mp3_path)
    ]).decode("utf-8").strip()
    duration = float(dur_raw)

    subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-i", str(mp3_path),
        "-ac", "1", "-ar", "16000", str(wav_16k)
    ], check=True)

    proc = subprocess.run([
        "ffmpeg", "-i", str(wav_16k),
        "-af", "silencedetect=noise=-35dB:d=0.16",
        "-f", "null", "-"
    ], stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")

    silences = []
    cur_start = None
    for line in proc.stderr.splitlines():
        m_s = re.search(r"silence_start:\s*([0-9.]+)", line)
        m_e = re.search(r"silence_end:\s*([0-9.]+)\s*\|\s*silence_duration:\s*([0-9.]+)", line)
        if m_s:
            cur_start = float(m_s.group(1))
        elif m_e and cur_start is not None:
            silences.append({
                "start": round(cur_start, 3),
                "end": round(float(m_e.group(1)), 3),
                "duration": round(float(m_e.group(2)), 3),
            })
            cur_start = None

    # Derive speech segments between silences
    speech_segments = []
    cursor = 0.0
    for s in silences:
        if s["start"] - cursor > 0.08:
            speech_segments.append({"start": round(cursor, 3), "end": s["start"]})
        cursor = s["end"]
    if duration - cursor > 0.08:
        speech_segments.append({"start": round(cursor, 3), "end": round(duration, 3)})

    report = {
        "audio_file": str(mp3_path),
        "duration": round(duration, 3),
        "silences": silences,
        "speech_segments": speech_segments,
    }
    report_path = build_dir / "停顿分析.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] 时长 {duration:.3f}s，检测到 {len(speech_segments)} 段语音，已写入: {report_path}")
    return report


def main():
    parser = argparse.ArgumentParser(description="MiniMax T2A v2 配音与停顿分析")
    parser.add_argument("--text-file", type=Path, help="包含 <#0.25#> 停顿标签的口播定稿路径")
    parser.add_argument("--analyze-only", type=Path, help="跳过 API 调用，直接分析已有 MP3")
    parser.add_argument("--out-dir", type=Path, required=True, help="本期作品目录")
    parser.add_argument("--voice", default="warm_male", help="voices.json 里的音色 key 或官方 voice_id")
    parser.add_argument("--out-name", default="旁白-MiniMax.mp3", help="输出 MP3 文件名")
    args = parser.parse_args()

    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    std_mp3 = out_dir / args.out_name

    if args.analyze_only:
        src_mp3 = args.analyze_only.resolve()
        if not src_mp3.is_file():
            raise FileNotFoundError(f"未找到指定的音频文件: {src_mp3}")
        if src_mp3 != std_mp3:
            shutil.copy2(src_mp3, std_mp3)
            print(f"[OK] 已将外部音频归档至标准路径: {std_mp3}")
        analyze_audio(std_mp3, out_dir)
        return

    if not args.text_file:
        print("错误：必须提供 --text-file 或 --analyze-only", file=sys.stderr)
        sys.exit(2)

    text = args.text_file.read_text(encoding="utf-8").strip()
    vcfg = load_voice_cfg(args.voice)
    synthesize_minimax(text, vcfg, std_mp3)
    analyze_audio(std_mp3, out_dir)


if __name__ == "__main__":
    main()
