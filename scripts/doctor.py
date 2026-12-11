# -*- coding: utf-8 -*-
"""
e8-book-studio 开机自检脚本（Preflight Doctor）
新用户或新 Agent 首次运行本 Skill 时先执行：
  python scripts/doctor.py
自动检查：
  1. 强依赖：Python (pillow/numpy/scipy)、ffmpeg/ffprobe、Skill 内置素材
  2. 可选能力：MINIMAX_API_KEY（全自动配音）、weread-skills / WEREAD_API_KEY（微信读书核书）
"""
import importlib.util
import os
import shutil
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def load_dotenv(env_path: Path):
    if not env_path.is_file():
        return False
    for raw in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and v and not os.environ.get(k):
            os.environ[k] = v
    return True


def main():
    cwd = Path.cwd()
    loaded_env = load_dotenv(cwd / ".env") or load_dotenv(SKILL_DIR / ".env")

    print("=" * 60)
    print("e8-book-studio 环境自检 (Preflight Doctor)")
    print(f"Skill 路径 : {SKILL_DIR}")
    print(f"当前工作区 : {cwd}")
    if loaded_env:
        print("凭据来源   : 已自动加载本地 .env 文件")
    print("=" * 60)

    hard_ok = True

    # 1. Python libraries
    missing_pkgs = [p for p in ("PIL", "numpy", "scipy") if importlib.util.find_spec(p) is None]
    if not missing_pkgs:
        print("[OK] Python 依赖 (pillow / numpy / scipy) 已就绪")
    else:
        hard_ok = False
        pip_names = ["pillow" if p == "PIL" else p for p in missing_pkgs]
        print(f"[MISSING] 缺少 Python 依赖: {', '.join(pip_names)}")
        print(f"          安装命令: pip install {' '.join(pip_names)}")

    # 2. FFmpeg / FFprobe
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        print("[OK] ffmpeg / ffprobe 已就绪")
    else:
        hard_ok = False
        print("[MISSING] 未在 PATH 中找到 ffmpeg / ffprobe（渲染成片必备）")
        print("          Windows: winget install Gyan.FFmpeg  |  macOS: brew install ffmpeg")

    # 3. Built-in Skill assets
    bgm_cnt = len(list((SKILL_DIR / "assets" / "bgm").glob("*.wav")))
    cov_cnt = len(list((SKILL_DIR / "assets" / "book_covers").glob("*.jpg")))
    hook_cnt = len(list((SKILL_DIR / "assets" / "hooks").glob("*.jpg")))
    sfx_ok = (SKILL_DIR / "assets" / "sfx" / "book_flick.wav").is_file() and (SKILL_DIR / "assets" / "sfx" / "book_snap.wav").is_file()
    if bgm_cnt >= 1 and cov_cnt >= 10 and hook_cnt >= 1 and sfx_ok:
        print(f"[OK] 内置固定素材库完整（{bgm_cnt} 首底乐 / {cov_cnt} 张书封库 / {hook_cnt} 张备用片头 / 翻书与锁封音效）")
    else:
        hard_ok = False
        print(f"[MISSING] 内置素材不完整（bgm={bgm_cnt}, covers={cov_cnt}, hooks={hook_cnt}, sfx={sfx_ok}）")

    # 3.5 Chinese serif font check (prevent tofu boxes on Linux / minimal Windows)
    custom_fonts = sorted(
        p for ext in ("*.ttf", "*.otf", "*.ttc")
        for p in (SKILL_DIR / "assets" / "fonts").glob(ext)
    ) if (SKILL_DIR / "assets" / "fonts").is_dir() else []
    sys_fonts = [
        Path(p) for p in (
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
        ) if Path(p).is_file()
    ]
    found_font = custom_fonts[0] if custom_fonts else (sys_fonts[0] if sys_fonts else None)
    if found_font:
        print(f"[OK] 中文字体已就绪（{found_font.name}）")
        if found_font.name.lower() in ("simsun.ttc", "msyh.ttc", "wqy-microhei.ttc"):
            print("     [TIP] 当前为系统回退字体；如需更接近电影衬线质感，可免费下载开源「思源宋体 NotoSerifSC-VF.ttf」放入 assets/fonts/ 目录")
    else:
        hard_ok = False
        print("[MISSING] 未检测到可用中文字体（直接渲染会导致中文字幕变方块乱码）")
        print("          Linux: sudo apt install -y fonts-noto-cjk  |  或将开源思源宋体 .ttf 放入 assets/fonts/ 目录")

    print("-" * 60)
    print("可选增强能力（未配置不会阻断运行，会自动降级）：")

    # 4. MiniMax API
    if os.environ.get("MINIMAX_API_KEY", "").strip():
        print("[OK] MiniMax API 已配置（MINIMAX_API_KEY 已生效，支持 10 秒全自动配音）")
    else:
        print("[OPTIONAL] 未配置 MINIMAX_API_KEY（当前将自动降级为：MiniMax 网页填稿或上传本地 MP3）")
        print(f"           若想开启全自动 API 配音：复制 {SKILL_DIR / '.env.example'} 为当前目录 .env 并填入 MINIMAX_API_KEY")
        print("           或临时设置环境变量：PowerShell `$env:MINIMAX_API_KEY=\"你的Key\"`  |  Bash `export MINIMAX_API_KEY=你的Key`")

    # 5. WeRead Skill / Key
    weread_skill_found = any(
        p.is_dir() for p in (
            SKILL_DIR.parent / "weread-skills",
            cwd / ".agents" / "skills" / "weread-skills",
            Path.home() / ".agents" / "skills" / "weread-skills",
        )
    )
    weread_key = bool(os.environ.get("WEREAD_API_KEY", "").strip())
    if weread_skill_found and weread_key:
        print("[OK] 微信读书 Skill 与 WEREAD_API_KEY 均已就绪（优先用于查书目与热门划线）")
    elif weread_skill_found:
        print("[OPTIONAL] 已检测到 weread-skills，但当前进程未设 WEREAD_API_KEY（可先走联网权威译本核验）")
        print("           Key 获取页: https://weread.qq.com/r/weread-skills （获取后写入 .env 的 WEREAD_API_KEY=wrk-xxxx）")
    else:
        print("[OPTIONAL] 未安装微信读书 Skill（不装也能直接做经典书，走联网权威译本核验）")
        print("           选装命令 : npx skills add Tencent/WeChatReading -g （仓库: https://github.com/Tencent/WeChatReading）")
        print("           Key 获取 : https://weread.qq.com/r/weread-skills")

    print("=" * 60)
    if hard_ok:
        print("结论：基础环境全部通过，可以立即开始制作！")
        sys.exit(0)
    else:
        print("结论：请先补齐上方 [MISSING] 强依赖后再运行。")
        sys.exit(1)


if __name__ == "__main__":
    main()
