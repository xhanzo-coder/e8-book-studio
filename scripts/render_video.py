# -*- coding: utf-8 -*-
"""
e8-book-studio 通用参数化 3:4 竖屏读书视频渲染引擎（v2 标杆母版）
完全路径无关：自动定位 Skill 内置音乐库/音效/书封库/固定片头库，仅从 --project project.json 读取本期配置。
素材支持：片头与 4 个场景既可用 .jpg/.png（Ken Burns 推拉），也可用 .mp4（逐帧解码，短于所需时长则往返循环）。

用法：
  python scripts/render_video.py --project <project_dir>/project.json
"""
import argparse
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont
from scipy import signal

SKILL_DIR = Path(__file__).resolve().parents[1]
MUSIC_CFG = SKILL_DIR / "config" / "music_library.json"
SFX_FLICK = SKILL_DIR / "assets" / "sfx" / "book_flick.wav"
SFX_SNAP = SKILL_DIR / "assets" / "sfx" / "book_snap.wav"
COVERS_CFG = SKILL_DIR / "config" / "book_covers.json"
HOOKS_CFG = SKILL_DIR / "config" / "hooks_library.json"

W, H = 1080, 1440
FPS = 30
SR = 48000


def find_font(candidates):
    for p in candidates:
        if p and os.path.exists(p):
            return p
    return None


CN_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\NotoSerifSC-VF.ttf",
    r"C:\Windows\Fonts\STSONG.TTF",
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    "/System/Library/Fonts/Songti.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-SemiBold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSerifCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
]
EN_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\georgia.ttf",
    r"C:\Windows\Fonts\times.ttf",
    "/System/Library/Fonts/Supplemental/Georgia.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
]
EN_ITALIC_CANDIDATES = [
    r"C:\Windows\Fonts\georgiai.ttf",
    r"C:\Windows\Fonts\timesi.ttf",
    "/System/Library/Fonts/Supplemental/Georgia Italic.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
]


def load_cn_font(size: int, weight: int = 600) -> ImageFont.FreeTypeFont:
    custom = sorted(
        str(x) for ext in ("*.ttf", "*.otf", "*.ttc")
        for x in (SKILL_DIR / "assets" / "fonts").glob(ext)
    ) if (SKILL_DIR / "assets" / "fonts").is_dir() else []
    p = find_font(custom + CN_FONT_CANDIDATES)
    if not p:
        return ImageFont.load_default()
    f = ImageFont.truetype(p, size)
    try:
        f.set_variation_by_axes([weight])
    except Exception:
        pass
    return f


def load_en_font(size: int, italic: bool = False) -> ImageFont.FreeTypeFont:
    p = find_font(EN_ITALIC_CANDIDATES if italic else EN_FONT_CANDIDATES) or find_font(EN_FONT_CANDIDATES)
    if not p:
        return ImageFont.load_default()
    return ImageFont.truetype(p, size)


VOICE_MASTER_AF = (
    "highpass=f=75,lowpass=f=15000,"
    "equalizer=f=180:width_type=o:width=1.2:g=-1.2,"
    "equalizer=f=950:width_type=o:width=1.2:g=1.0,"
    "equalizer=f=3100:width_type=o:width=1.2:g=2.4,"
    "equalizer=f=7200:width_type=o:width=1.2:g=1.2,"
    "acompressor=threshold=-23dB:ratio=3.5:attack=7:release=140:makeup=3,"
    "alimiter=limit=0.95"
)


def read_pcm_f32(path: Path, channels: int = 2, sr: int = SR, af: str = None) -> np.ndarray:
    cmd = ["ffmpeg", "-v", "error", "-i", str(path)]
    if af:
        cmd += ["-af", af]
    cmd += ["-f", "f32le", "-acodec", "pcm_f32le", "-ar", str(sr), "-ac", str(channels), "-"]
    raw = subprocess.check_output(cmd)
    return np.frombuffer(raw, dtype=np.float32).reshape(-1, channels).copy()


def write_wav_pcm24(path: Path, data: np.ndarray, sr: int = SR):
    data = np.clip(data, -0.999, 0.999).astype(np.float32)
    proc = subprocess.Popen([
        "ffmpeg", "-y", "-v", "error",
        "-f", "f32le", "-ar", str(sr), "-ac", str(data.shape[1]), "-i", "-",
        "-c:a", "pcm_s24le", str(path)
    ], stdin=subprocess.PIPE)
    proc.stdin.write(data.tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError(f"Failed writing WAV: {path}")


def resolve_path(base_dir: Path, raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (base_dir / p).resolve()


VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}


def norm_title(s: str) -> str:
    return re.sub(r"[《》\s·・\-—_:：,，.。'\"“”‘’]", "", str(s or "")).lower()


def load_cover_index() -> dict:
    return json.loads(COVERS_CFG.read_text(encoding="utf-8")).get("covers", {})


def find_cover_slug(index: dict, title: str):
    nt = norm_title(title)
    for slug, info in index.items():
        names = [info.get("title", ""), slug] + list(info.get("aliases", []))
        if nt in {norm_title(n) for n in names if n}:
            return slug
    return None


def resolve_cover_target(cfg: dict, proj_dir: Path):
    """返回 (封面文件路径, 目标书 slug 或 None)。cover_target='auto' 时按书名查书封库。"""
    index = load_cover_index()
    raw = cfg["assets"].get("cover_target", "auto")
    slug = find_cover_slug(index, cfg["book_title"])
    if raw in ("auto", "", None):
        if not slug:
            sys.exit(f"[ERROR] 书封库里没有《{cfg['book_title']}》。请先入库一次：\n"
                     f"  python scripts/add_book_cover.py --title \"{cfg['book_title']}\" --author \"作者名\"\n"
                     f"或在 project.json 的 assets.cover_target 里填入自备封面路径。")
        return SKILL_DIR / index[slug]["file"], slug
    return resolve_path(proj_dir, raw), slug


def resolve_hook(raw: str, proj_dir: Path) -> Path:
    if isinstance(raw, str) and raw.startswith("hook:"):
        name = raw.split(":", 1)[1].strip()
        hooks = json.loads(HOOKS_CFG.read_text(encoding="utf-8")).get("hooks", {})
        if name not in hooks:
            sys.exit(f"[ERROR] 固定片头库没有 '{name}'，可选：{', '.join(hooks)}")
        return SKILL_DIR / hooks[name]["file"]
    return resolve_path(proj_dir, raw)


class Media:
    """统一的图片/视频素材：at(t) 返回时刻 t 的 RGB 画面。"""

    def __init__(self, path: Path, work_dir: Path):
        self.path = Path(path)
        if not self.path.exists():
            sys.exit(f"[ERROR] 素材不存在: {self.path}")
        self.is_video = self.path.suffix.lower() in VIDEO_EXT
        self.n = 0
        if self.is_video:
            self.dir = work_dir / "_frames" / f"{self.path.stem}_{abs(hash(str(self.path))) % 10**6}"
            shutil.rmtree(self.dir, ignore_errors=True)
            self.dir.mkdir(parents=True, exist_ok=True)
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(self.path), "-an",
                            "-vf", f"fps={FPS},scale='min(iw,1920)':-2",
                            "-q:v", "2", str(self.dir / "%05d.jpg")], check=True)
            self.n = len(list(self.dir.glob("*.jpg")))
            if self.n == 0:
                sys.exit(f"[ERROR] 视频解码失败: {self.path}")
            self._load = lru_cache(maxsize=6)(self._load_idx)
        else:
            self.img = Image.open(self.path).convert("RGB")

    def _load_idx(self, i: int) -> Image.Image:
        return Image.open(self.dir / f"{i + 1:05d}.jpg").convert("RGB")

    def at(self, t: float = 0.0) -> Image.Image:
        if not self.is_video:
            return self.img
        k = max(0, int(t * FPS))
        if self.n > 1:  # 往返循环，避免硬跳
            period = 2 * (self.n - 1)
            k %= period
            if k >= self.n:
                k = period - k
        return self._load(min(k, self.n - 1))

    def still(self) -> Image.Image:
        return self.img if not self.is_video else self._load(self.n // 2)

    def cleanup(self):
        if self.is_video:
            shutil.rmtree(self.dir, ignore_errors=True)


def carousel_plan(tl: dict):
    """返回 (起点, 每张秒数, 张数, 定格时刻)。新版以 carousel_lock 倒推，每张约 4 帧；兼容旧版 step/count。"""
    c_start = float(tl["carousel_start"])
    if "carousel_lock" in tl:
        lock = float(tl["carousel_lock"])
        frames_per = int(tl.get("carousel_frames_per_card", 4))
        count = max(4, int(round((lock - c_start) * FPS / frames_per)))
        return c_start, (lock - c_start) / count, count, lock
    step = float(tl.get("carousel_step", 0.15))
    count = int(tl.get("carousel_count", 9))
    return c_start, step, count, c_start + count * step


def pick_carousel(exclude_slug, title: str, count: int):
    """目标书不入轮播；按书名种子打乱，保证相邻不重复。返回封面路径列表。"""
    index = load_cover_index()
    slugs = [k for k in sorted(index) if k != exclude_slug and (SKILL_DIR / index[k]["file"]).exists()]
    if len(slugs) < 6:
        sys.exit("[ERROR] 书封库可用封面不足 6 张，请先用 add_book_cover.py 补库。")
    rng = random.Random(title)
    order = []
    while len(order) < count:
        batch = slugs[:]
        rng.shuffle(batch)
        if order and batch[0] == order[-1]:
            batch[0], batch[-1] = batch[-1], batch[0]
        order += batch
    return [SKILL_DIR / index[s]["file"] for s in order[:count]]


def parse_srt(path: Path):
    text = path.read_text(encoding="utf-8").strip()
    blocks = re.split(r"\r?\n\r?\n", text)
    items = []
    ts_re = re.compile(r"(\d+):(\d+):(\d+),(\d+)\s*-->\s*(\d+):(\d+):(\d+),(\d+)")
    for b in blocks:
        lines = [ln.strip() for ln in b.splitlines() if ln.strip()]
        if len(lines) < 3:
            continue
        m = ts_re.search(lines[1])
        if not m:
            continue
        h1, m1, s1, ms1, h2, m2, s2, ms2 = map(int, m.groups())
        t0 = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0
        t1 = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0
        zh = lines[2]
        en = lines[3] if len(lines) > 3 else ""
        items.append((t0, t1, zh, en))
    assert len(items) > 0, f"SRT 解析为空，请检查时间码格式 (00:00:XX,YYY): {path}"
    return items


def fit_cover(img: Image.Image, tw: int, th: int) -> Image.Image:
    iw, ih = img.size
    scale = max(tw / iw, th / ih)
    nw, nh = int(round(iw * scale)), int(round(ih * scale))
    im = img.resize((nw, nh), Image.Resampling.LANCZOS)
    x0 = (nw - tw) // 2
    y0 = (nh - th) // 2
    return im.crop((x0, y0, x0 + tw, y0 + th))


def ken_burns_crop(src: Image.Image, tw: int, th: int, progress: float,
                   z0: float = 1.0, z1: float = 1.07,
                   px0: float = 0.0, px1: float = 0.0,
                   py0: float = 0.0, py1: float = 0.0) -> Image.Image:
    p = max(0.0, min(1.0, progress))
    z = z0 + (z1 - z0) * p
    px = px0 + (px1 - px0) * p
    py = py0 + (py1 - py0) * p
    iw, ih = src.size
    target_ratio = tw / th
    if (iw / ih) > target_ratio:
        base_h = ih
        base_w = ih * target_ratio
    else:
        base_w = iw
        base_h = iw / target_ratio
    cw, ch = base_w / z, base_h / z
    cx = max(cw * 0.5, min(iw - cw * 0.5, iw * 0.5 + px * (iw - cw) * 0.5))
    cy = max(ch * 0.5, min(ih - ch * 0.5, ih * 0.5 + py * (ih - ch) * 0.5))
    return src.crop((cx - cw * 0.5, cy - ch * 0.5, cx + cw * 0.5, cy + ch * 0.5)).resize((tw, th), Image.Resampling.BICUBIC)


def build_book_card(cover_path: Path) -> Image.Image:
    raw = Image.open(cover_path).convert("RGB")
    bg = fit_cover(raw, W, H).filter(ImageFilter.GaussianBlur(radius=34))
    bg = ImageEnhance.Brightness(bg).enhance(0.56)
    bg = ImageEnhance.Color(bg).enhance(0.88)
    base_cw, base_ch = 810, 1090
    cov = fit_cover(raw, base_cw, base_ch)
    if raw.size[0] < base_cw:  # 低分辨率封面放大后做轻度锐化
        cov = cov.filter(ImageFilter.UnsharpMask(radius=2.2, percent=90, threshold=2))
    canvas = bg.convert("RGBA")
    pad = 60
    sh = Image.new("RGBA", (base_cw + pad * 2, base_ch + pad * 2), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rectangle([pad, pad + 14, pad + base_cw, pad + base_ch + 14], fill=(0, 0, 0, 165))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=28))
    x0, y0 = (W - base_cw) // 2, (H - base_ch) // 2 - 20
    canvas.alpha_composite(sh, (x0 - pad, y0 - pad))
    canvas.paste(cov, (x0, y0))
    return canvas.convert("RGB")


def make_vignette_overlay() -> Image.Image:
    arr = np.zeros((H, W, 4), dtype=np.uint8)
    y = np.linspace(0.0, 1.0, H)[:, None]
    top_a = np.clip((0.24 - y) / 0.24, 0.0, 1.0) ** 1.6 * 145
    bot_a = np.clip((y - 0.70) / 0.30, 0.0, 1.0) ** 1.5 * 195
    arr[:, :, 3] = np.broadcast_to(np.clip(top_a + bot_a, 0, 220).astype(np.uint8), (H, W))
    return Image.fromarray(arr)


def draw_text_with_shadow(layer: Image.Image, text: str, font, cx: int, cy: int, fill,
                          shadow_alpha: int = 215, blur: int = 5, letter_spacing: int = 0):
    widths = [font.getlength(ch) for ch in text]
    total_w = sum(widths) + letter_spacing * max(0, len(text) - 1)
    bbox = font.getbbox(text)
    th = bbox[3] - bbox[1]
    cur_x = cx - total_w / 2
    y = int(round(cy - th / 2 - bbox[1]))

    sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    tx = cur_x
    for ch, cw in zip(text, widths):
        sd.text((tx, y + 2), ch, font=font, fill=(0, 0, 0, shadow_alpha))
        tx += cw + letter_spacing
    sh = sh.filter(ImageFilter.GaussianBlur(radius=blur))
    layer.alpha_composite(sh)

    d = ImageDraw.Draw(layer)
    tx = cur_x
    for ch, cw in zip(text, widths):
        d.text((tx, y), ch, font=font, fill=fill)
        tx += cw + letter_spacing


def ease_out_cubic(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1.0 - (1.0 - x) ** 3


def ease_in_out_sine(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 0.5 - 0.5 * math.cos(math.pi * x)


def active_rms(samples: np.ndarray, floor_db: float = -36.0) -> float:
    mono = np.mean(samples.astype(np.float64), axis=1) if samples.ndim == 2 else samples.astype(np.float64)
    # Compute 50ms frame RMS and average active frames above floor_db
    hop = max(1, SR // 20)
    n_frames = len(mono) // hop
    if n_frames == 0:
        return float(np.sqrt(np.mean(mono ** 2) + 1e-12))
    frames = mono[:n_frames * hop].reshape(n_frames, hop)
    frm_rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
    thresh = 10.0 ** (floor_db / 20.0)
    active = frm_rms[frm_rms > thresh]
    if len(active) == 0:
        return float(np.sqrt(np.mean(mono ** 2) + 1e-12))
    return float(np.sqrt(np.mean(active ** 2)))


def build_audio(cfg: dict, proj_dir: Path, total_dur: float, out_audio: Path):
    total_samples = int(round(total_dur * SR))
    voice_path = resolve_path(proj_dir, cfg["voice_mp3"])
    use_master = cfg.get("voice_master", True)
    voice = read_pcm_f32(voice_path, channels=2, sr=SR, af=VOICE_MASTER_AF if use_master else None)

    music_lib = json.loads(MUSIC_CFG.read_text(encoding="utf-8"))
    mix_std = music_lib.get("mix_standard", {})
    track_key = cfg.get("music_track", music_lib.get("default_track", "calm_fate"))
    if track_key in music_lib["tracks"]:
        tinfo = music_lib["tracks"][track_key]
        bgm_path = SKILL_DIR / tinfo["file"]
    else:
        tinfo = {}
        bgm_path = resolve_path(proj_dir, track_key)

    stem = read_pcm_f32(bgm_path, channels=2, sr=SR)
    bgm = np.zeros((total_samples, 2), dtype=np.float32)
    if len(stem) >= total_samples:
        bgm[:] = stem[:total_samples]
    else:
        # Smooth crossfaded repeat if a custom track is shorter than total_dur
        xfade = min(int(0.8 * SR), len(stem) // 4)
        pos = 0
        while pos < total_samples:
            chunk = min(len(stem), total_samples - pos)
            if pos == 0:
                bgm[0:chunk] = stem[:chunk]
                pos += chunk
            else:
                ov = min(xfade, pos, chunk)
                ramp = (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, ov)))[:, None]
                bgm[pos - ov:pos] = bgm[pos - ov:pos] * (1.0 - ramp) + stem[:ov] * ramp
                rem = min(len(stem) - ov, total_samples - pos)
                if rem > 0:
                    bgm[pos:pos + rem] = stem[ov:ov + rem]
                pos += max(1, rem)

    # Gentle 0.4s intro fade-in and 1.6s outro fade-out on BGM
    in_n = min(int(0.4 * SR), total_samples)
    bgm[:in_n] *= np.linspace(0.0, 1.0, in_n)[:, None]
    fade_n = min(int(1.6 * SR), total_samples)
    bgm[-fade_n:] *= (0.5 + 0.5 * np.cos(np.linspace(0, np.pi, fade_n)))[:, None]

    # Pad mastered voice (already high-passed / EQ'd / lightly compressed via VOICE_MASTER_AF)
    voice_pad = np.zeros((total_samples, 2), dtype=np.float32)
    vlen = min(len(voice), total_samples)
    if use_master:
        voice_pad[:vlen] = voice[:vlen]
    else:
        sos_v = signal.butter(2, 65, fs=SR, btype="highpass", output="sos")
        voice_pad[:vlen] = signal.sosfilt(sos_v, voice[:vlen], axis=0)

    v_rms = active_rms(voice_pad[:vlen], floor_db=-34.0)
    b_rms = active_rms(bgm[:vlen], floor_db=-45.0)

    # Dynamic dB calibration: BGM sits clearly below voice (-12.5 dB under narration, -7.5 dB on silent end card)
    under_db = float(tinfo.get("bgm_under_voice_db", mix_std.get("bgm_under_voice_db", -12.5)))
    end_db = float(tinfo.get("bgm_end_card_db", mix_std.get("bgm_end_card_db", -7.5)))
    sfx_db = float(mix_std.get("sfx_rel_voice_db", -4.5))

    bgm_under_gain = (v_rms * (10.0 ** (under_db / 20.0))) / (b_rms + 1e-9)
    bgm_end_gain = (v_rms * (10.0 ** (end_db / 20.0))) / (b_rms + 1e-9)

    tl = cfg["timeline"]
    end_card_t = float(tl["end_card_start"])
    t_arr = np.arange(total_samples, dtype=np.float32) / SR
    # Smooth 0.8s ramp from under_gain to end_gain when narration ends
    ramp_p = np.clip((t_arr - end_card_t) / 0.8, 0.0, 1.0)
    bgm_env = (bgm_under_gain + (bgm_end_gain - bgm_under_gain) * ramp_p)[:, None].astype(np.float32)

    # SFX layering calibrated clearly ABOVE BGM (+8 dB above BGM, -4.5 dB rel voice)
    flick = read_pcm_f32(SFX_FLICK, channels=2, sr=SR)
    snap = read_pcm_f32(SFX_SNAP, channels=2, sr=SR)
    flick_norm = flick / (np.sqrt(np.mean(flick ** 2)) + 1e-9)
    snap_norm = snap / (np.sqrt(np.mean(snap ** 2)) + 1e-9)
    sfx_ref = v_rms * (10.0 ** (sfx_db / 20.0))

    sfx = np.zeros((total_samples, 2), dtype=np.float32)
    kw_pos = int(tl["keyword_time"] * SR)
    end_kw = min(total_samples, kw_pos + len(snap_norm))
    sfx[kw_pos:end_kw] += snap_norm[:end_kw - kw_pos] * (sfx_ref * 0.45)

    c_start, c_step, c_count, lock_t = carousel_plan(tl)

    for i in range(c_count):
        pos = int((c_start + i * c_step) * SR)
        g = 0.85 if i % 2 == 0 else 0.70
        ep = min(total_samples, pos + len(flick_norm))
        sfx[pos:ep] += flick_norm[:ep - pos] * (sfx_ref * g)
        es = min(total_samples, pos + len(snap_norm))
        sfx[pos:es] += snap_norm[:es - pos] * (sfx_ref * g * 0.55)

    lock_pos = int(lock_t * SR)
    t_th = np.linspace(0.0, 0.18, int(0.18 * SR))
    phase = 2.0 * np.pi * np.cumsum(95.0 * np.exp(-t_th * 6.0) + 42.0) / SR
    thump = (np.sin(phase) * np.exp(-t_th * 18.0)).astype(np.float32)[:, None]
    thump /= (np.sqrt(np.mean(thump ** 2)) + 1e-9)
    eth = min(total_samples, lock_pos + len(thump))
    sfx[lock_pos:eth] += thump[:eth - lock_pos] * (sfx_ref * 0.85)
    els = min(total_samples, lock_pos + len(snap_norm))
    sfx[lock_pos:els] += snap_norm[:els - lock_pos] * (sfx_ref * 0.90)

    mix_raw = voice_pad + bgm * bgm_env + sfx
    # Prevent pre-loudnorm clipping while preserving exact relative ratios
    peak = float(np.max(np.abs(mix_raw)))
    if peak > 0.95:
        mix_raw = mix_raw * (0.95 / peak)

    tmp_wav = out_audio.parent / "_mix_raw.wav"
    write_wav_pcm24(tmp_wav, mix_raw, sr=SR)
    target_lufs = float(mix_std.get("master_lufs", -12.5))
    target_tp = float(mix_std.get("master_true_peak_dbtp", -1.2))
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-i", str(tmp_wav),
        "-af", f"loudnorm=I={target_lufs}:TP={target_tp}:LRA=7",
        "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s24le", str(out_audio)
    ], check=True)
    tmp_wav.unlink(missing_ok=True)
    print(f"[1/3] Audio mixed ({track_key}): voice_rms={20*math.log10(v_rms+1e-9):.1f}dB, "
          f"bgm_under={under_db:+.1f}dB rel voice, sfx={sfx_db:+.1f}dB rel voice -> {out_audio}")


def render(cfg: dict, proj_dir: Path):
    build_dir = proj_dir / "制作"
    build_dir.mkdir(parents=True, exist_ok=True)

    tl = cfg["timeline"]
    total_dur = float(tl["total_duration"])
    total_frames = int(round(total_dur * FPS))
    out_audio = build_dir / "总混音.wav"
    out_mp4 = resolve_path(proj_dir, cfg.get("output_mp4", f"{cfg['book_title']}-成片.mp4"))
    out_sheet = build_dir / "成片逐帧核验.jpg"
    out_open_sheet = build_dir / "片头六秒核验.jpg"

    build_audio(cfg, proj_dir, total_dur, out_audio)

    print("[2/3] Loading assets, covers, and typography...")
    subs = parse_srt(resolve_path(proj_dir, cfg["srt_path"]))
    f_zh = load_cn_font(45, weight=600)
    f_en = load_en_font(22, italic=False)
    sub_layers = []
    for t0, t1, zh, en in subs:
        ly = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw_text_with_shadow(ly, zh, f_zh, W // 2, 1118, (248, 210, 110, 255), shadow_alpha=235, blur=5, letter_spacing=2)
        if en:
            draw_text_with_shadow(ly, en, f_en, W // 2, 1178, (232, 227, 216, 235), shadow_alpha=225, blur=4)
        sub_layers.append((t0, t1, ly))
    print(f"    Loaded {len(sub_layers)} bilingual subtitle cues.")

    vignette = make_vignette_overlay()

    # Header
    header_ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    title_text = cfg["book_title"]
    t_size = 64 if len(title_text) <= 4 else 56
    t_space = 18 if len(title_text) <= 4 else 10
    draw_text_with_shadow(header_ov, title_text, load_cn_font(t_size, 600), W // 2, 118, (248, 245, 238, 250), 195, 6, t_space)
    draw_text_with_shadow(header_ov, cfg["author_line"], load_cn_font(24, 400), W // 2, 184, (214, 210, 202, 230), 180, 4, 3)

    # Keyword crop
    kw_txt = cfg["keyword"]
    kw_crop = Image.new("RGBA", (460, 200), (0, 0, 0, 0))
    f_kw = load_cn_font(82, 700)
    glow = Image.new("RGBA", (460, 200), (0, 0, 0, 0))
    draw_text_with_shadow(glow, kw_txt, f_kw, 230, 100, (252, 214, 108, 175), 0, 1, 18)
    glow = glow.filter(ImageFilter.GaussianBlur(radius=18))
    kw_crop.alpha_composite(glow)
    draw_text_with_shadow(kw_crop, kw_txt, f_kw, 230, 100, (252, 218, 118, 255), 200, 4, 18)

    assets = cfg["assets"]
    shot0 = Media(resolve_hook(assets["shot0_hook_wide"], proj_dir), build_dir)
    scenes = [Media(resolve_path(proj_dir, assets[f"shot{i}_scene{i-1}"]), build_dir) for i in (2, 3, 4, 5)]
    target_path, target_slug = resolve_cover_target(cfg, proj_dir)
    target_card = build_book_card(target_path)

    c_start, c_step, c_count, lock_t = carousel_plan(tl)
    carousel_paths = pick_carousel(target_slug, cfg["book_title"], c_count)
    card_cache = {}
    for pth in carousel_paths:
        if pth not in card_cache:
            card_cache[pth] = build_book_card(pth)
    carousel_cards = [card_cache[pth] for pth in carousel_paths]
    print(f"    Hook: {shot0.path.name} | target cover: {target_path.name} | carousel: {c_count} cards "
          f"x {c_step * FPS:.1f} frames (target excluded: {target_slug})")

    # End quote card
    bg_end = fit_cover(scenes[-1].still(), W, H).filter(ImageFilter.GaussianBlur(radius=22))
    bg_end = ImageEnhance.Color(ImageEnhance.Brightness(bg_end).enhance(0.24)).enhance(0.66).convert("RGBA")
    eq = cfg["end_quote"]
    f_q = load_cn_font(36, 500)
    yq = 555
    for ln in eq["zh_lines"]:
        draw_text_with_shadow(bg_end, ln, f_q, W // 2, yq, (245, 241, 232, 245), 210, 6, 2)
        yq += 66
    ye = yq + 32
    f_qe = load_en_font(19, italic=True)
    for ln in eq.get("en_lines", []):
        draw_text_with_shadow(bg_end, ln, f_qe, W // 2, ye, (176, 171, 162, 210), 180, 4)
        ye += 32
    draw_text_with_shadow(bg_end, eq["attribution"], load_cn_font(23, 400), W // 2, ye + 58, (216, 192, 138, 235), 190, 4, 2)
    end_card = bg_end.convert("RGB")

    # Flare map
    yy, xx = np.mgrid[0:H, 0:W]
    flare_map = np.clip(
        np.exp(-((yy - H * 0.5) / 170.0) ** 2 * 1.1 - ((xx - W * 0.5) / 580.0) ** 2 * 0.25) * 0.85 +
        np.exp(-((yy - H * 0.5) / 340.0) ** 2 - ((xx - W * 0.5) / 340.0) ** 2) * 0.75, 0.0, 1.0
    )
    flare_arr = np.stack([flare_map * 255.0, flare_map * 244.0, flare_map * 218.0], axis=-1).astype(np.float32)

    kw_t = float(tl["keyword_time"])
    body_start = float(tl["body_start"])
    cuts = [float(x) for x in tl["scene_cuts"]]  # 3 cut times between the 4 scenes
    end_card_start = float(tl["end_card_start"])

    carousel_order = list(range(c_count))

    # Sampling points for visual sheets
    inspect_times = np.linspace(0.4, total_dur - 1.5, 15).tolist()
    inspect_frames = {int(round(t * FPS)): t for t in inspect_times}
    open_times = np.linspace(0.0, min(body_start + 0.5, total_dur - 0.5), 15).tolist()
    open_frames = {int(round(t * FPS)): t for t in open_times}
    captured, captured_open = {}, {}

    proc = subprocess.Popen([
        "ffmpeg", "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-i", str(out_audio),
        "-c:v", "libx264", "-preset", "medium", "-crf", "16",
        "-profile:v", "high", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest",
        str(out_mp4)
    ], stdin=subprocess.PIPE)

    bounds = [body_start - 0.35, cuts[0], cuts[1], cuts[2], end_card_start]

    def get_scene(idx: int, t: float) -> Image.Image:
        t0, t1 = bounds[idx], bounds[idx + 1]
        p = (t - t0) / max(0.5, t1 - t0)
        motions = [(1.00, 1.075, 0.0, 0.0, 0.02, -0.05),
                   (1.00, 1.065, -0.02, 0.04, 0.0, 0.0),
                   (1.00, 1.085, -0.02, 0.04, 0.03, -0.04),
                   (1.00, 1.080, 0.0, 0.0, 0.03, -0.04)]
        z0, z1, px0, px1, py0, py1 = motions[idx]
        return ken_burns_crop(scenes[idx].at(max(0.0, t - t0)), W, H, p, z0, z1, px0, px1, py0, py1)

    def dip_blend(a_im, b_im, alpha, dip=0.22):
        a = ease_in_out_sine(alpha)
        return ImageEnhance.Brightness(Image.blend(a_im, b_im, a)).enhance(1.0 - dip * math.sin(a * math.pi))

    print(f"[3/3] Rendering {total_frames} frames ({total_dur:.2f}s @ {FPS}fps)...")
    for f in range(total_frames):
        t = f / FPS
        if t < c_start:
            canvas = Image.new("RGB", (W, H), (6, 6, 8))
            p = t / c_start
            band_full = ken_burns_crop(shot0.at(t), 1080, 608, p, 1.00, 1.09, -0.03, 0.03)
            if t < 0.28:
                band_full = ImageEnhance.Brightness(band_full).enhance(t / 0.28)
            if t < kw_t:
                expand_t = max(0.3, kw_t - 0.33)
                if t < expand_t:
                    bg_b = ImageEnhance.Brightness(band_full.filter(ImageFilter.GaussianBlur(7))).enhance(0.62)
                    canvas.paste(bg_b, (0, 416))
                    sp = ease_out_cubic(t / min(1.15, expand_t))
                    pw, ph = 560, 315
                    pip = ken_burns_crop(shot0.at(t), pw, ph, p, 1.18, 1.24, 0.02, 0.04, -0.06, -0.06)
                    px = int(round((W + 40) + (int(W * 0.56 - pw * 0.5) - (W + 40)) * sp))
                    py = 416 + (608 - ph) // 2
                    rgba = canvas.convert("RGBA")
                    sh = Image.new("RGBA", (pw + 30, ph + 30), (0, 0, 0, 0))
                    ImageDraw.Draw(sh).rectangle([15, 15, 15 + pw, 15 + ph], fill=(0, 0, 0, 175))
                    rgba.alpha_composite(sh.filter(ImageFilter.GaussianBlur(12)), (px - 15, py - 15))
                    rgba.paste(pip, (px, py))
                    ImageDraw.Draw(rgba).rectangle([px, py, px + pw - 1, py + ph - 1], outline=(235, 228, 212, 110), width=1)
                    canvas = rgba.convert("RGB")
                else:
                    ep = ease_in_out_sine((t - expand_t) / (kw_t - expand_t))
                    bg_b = ImageEnhance.Brightness(band_full.filter(ImageFilter.GaussianBlur(max(1, int(7 * (1 - ep)))))).enhance(0.62 + 0.38 * ep)
                    canvas.paste(bg_b, (0, 416))
                    pw = int(round(560 + (1080 - 560) * ep))
                    ph = int(round(315 + (608 - 315) * ep))
                    pip = ken_burns_crop(shot0.at(t), pw, ph, p, 1.18 * (1 - ep) + 1.04 * ep, 1.24 * (1 - ep) + 1.06 * ep)
                    px = int(round(int(W * 0.56 - 280) * (1 - ep)))
                    canvas.paste(pip, (px, 416 + (608 - ph) // 2))
            else:
                canvas.paste(band_full, (0, 416))
                if t < kw_t + 0.24:
                    fp = (t - kw_t) / 0.24
                    fv = math.sin((1.0 - fp) * math.pi * 0.5) ** 2.2 * 0.65
                    arr = np.asarray(canvas, dtype=np.float32)
                    arr[416:1024] = np.clip(arr[416:1024] + flare_arr[416:1024] * fv, 0, 255)
                    canvas = Image.fromarray(arr.astype(np.uint8))
                kp = ease_out_cubic((t - kw_t) / 0.22)
                ks = 1.16 - 0.16 * kp
                kw_rs = kw_crop.resize((int(round(kw_crop.width * ks)), int(round(kw_crop.height * ks))), Image.Resampling.BICUBIC)
                if kp < 0.99:
                    kw_rs.putalpha(kw_rs.split()[3].point(lambda v: int(v * kp)))
                rgba = canvas.convert("RGBA")
                rgba.alpha_composite(kw_rs, ((W - kw_rs.width) // 2, 215 - kw_rs.height // 2))
                canvas = rgba.convert("RGB")
            if t >= c_start - 0.30:
                fp = (t - (c_start - 0.30)) / 0.30
                arr = np.asarray(canvas, dtype=np.float32)
                canvas = Image.fromarray(np.clip(arr + flare_arr * (fp ** 1.8 * 1.35) + 95.0 * (fp ** 3), 0, 255).astype(np.uint8))
        elif t < lock_t:
            dt = t - c_start
            sidx = min(c_count - 1, int(dt / c_step))
            lp = (dt - sidx * c_step) / c_step
            z = 1.07 - 0.07 * ease_out_cubic(min(1.0, lp * 2.2))
            canvas = ken_burns_crop(carousel_cards[carousel_order[sidx]], W, H, 0.0, z, z)
            if lp < 0.22:
                canvas = canvas.filter(ImageFilter.GaussianBlur(1.4))
            if dt < 0.14:
                arr = np.asarray(canvas, dtype=np.float32)
                canvas = Image.fromarray(np.clip(arr + flare_arr * ((1.0 - dt / 0.14) ** 2 * 0.85), 0, 255).astype(np.uint8))
        elif t < body_start:
            dt = t - lock_t
            if dt < 0.22:
                z = 1.10 - 0.10 * ease_out_cubic(dt / 0.22)
                canvas = ken_burns_crop(target_card, W, H, 0.0, z, z)
            elif t < body_start - 0.35:
                p = (t - (lock_t + 0.22)) / max(0.1, (body_start - 0.35) - (lock_t + 0.22))
                canvas = ken_burns_crop(target_card, W, H, p, 1.00, 1.045)
            else:
                ep = ease_in_out_sine((t - (body_start - 0.35)) / 0.35)
                cz = ken_burns_crop(target_card, W, H, 0.0, 1.045 + 0.14 * ep, 1.045 + 0.14 * ep)
                canvas = Image.blend(cz, get_scene(0, t), ep)
        elif t < end_card_start:
            d = 0.45
            if t < cuts[0] - d:
                canvas = get_scene(0, t)
            elif t < cuts[0]:
                canvas = dip_blend(get_scene(0, t), get_scene(1, t), (t - (cuts[0] - d)) / d)
            elif t < cuts[1] - d:
                canvas = get_scene(1, t)
            elif t < cuts[1]:
                canvas = dip_blend(get_scene(1, t), get_scene(2, t), (t - (cuts[1] - d)) / d)
            elif t < cuts[2] - d:
                canvas = get_scene(2, t)
            elif t < cuts[2]:
                canvas = dip_blend(get_scene(2, t), get_scene(3, t), (t - (cuts[2] - d)) / d)
            elif t < end_card_start - 0.50:
                canvas = get_scene(3, t)
            else:
                canvas = dip_blend(get_scene(3, t), end_card, (t - (end_card_start - 0.50)) / 0.50, dip=0.18)
        else:
            canvas = end_card
            if t >= total_dur - 0.55:
                canvas = ImageEnhance.Brightness(canvas).enhance(max(0.0, (total_dur - t) / 0.55))

        rgba = canvas.convert("RGBA")
        if body_start - 0.35 <= t < end_card_start:
            oa = 1.0
            if t < body_start:
                oa = ease_in_out_sine((t - (body_start - 0.35)) / 0.35)
            elif t > end_card_start - 0.50:
                oa = max(0.0, (end_card_start - t) / 0.50)
            if oa >= 0.999:
                rgba.alpha_composite(vignette)
                rgba.alpha_composite(header_ov)
            else:
                vt = vignette.copy(); vt.putalpha(vt.split()[3].point(lambda v: int(v * oa)))
                ht = header_ov.copy(); ht.putalpha(ht.split()[3].point(lambda v: int(v * oa)))
                rgba.alpha_composite(vt); rgba.alpha_composite(ht)

        for t0, t1, sov in sub_layers:
            if t0 <= t < t1:
                rgba.alpha_composite(sov)
                break

        rgb = rgba.convert("RGB")
        proc.stdin.write(rgb.tobytes())
        if f in inspect_frames:
            captured[f] = (inspect_frames[f], rgb.copy())
        if f in open_frames:
            captured_open[f] = (open_frames[f], rgb.copy())
        if f % 240 == 0 or f == total_frames - 1:
            print(f"    Frame {f+1}/{total_frames} ({t:.2f}s)")

    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("FFmpeg render failed")

    def save_sheet(items_dict, out_p):
        cols, rows, tw, th, pad, lh = 5, 3, 270, 360, 12, 28
        sh = Image.new("RGB", (cols * (tw + pad) + pad, rows * (th + lh + pad) + pad), (18, 18, 22))
        sd = ImageDraw.Draw(sh)
        fl = load_en_font(16)
        for i, (_, (sec, im)) in enumerate(sorted(items_dict.items())[:15]):
            r, c = divmod(i, cols)
            x, y = pad + c * (tw + pad), pad + r * (th + lh + pad)
            sh.paste(im.resize((tw, th), Image.Resampling.LANCZOS), (x, y))
            sd.text((x + 6, y + th + 5), f"{sec:05.2f}s", font=fl, fill=(220, 220, 220))
        sh.save(out_p, quality=92)

    shot0.cleanup()
    for m in scenes:
        m.cleanup()
    shutil.rmtree(build_dir / "_frames", ignore_errors=True)
    save_sheet(captured, out_sheet)
    save_sheet(captured_open, out_open_sheet)
    print(f"[OK] 成片: {out_mp4}")
    print(f"[OK] 核验图: {out_sheet} | {out_open_sheet}")


def main():
    ap = argparse.ArgumentParser(description="e8-book-studio 通用渲染引擎")
    ap.add_argument("--project", type=Path, required=True, help="project.json 路径")
    args = ap.parse_args()
    proj_json = args.project.resolve()
    cfg = json.loads(proj_json.read_text(encoding="utf-8"))
    render(cfg, proj_json.parent)


if __name__ == "__main__":
    main()
