# 📚 e8-book-studio

> **一句话让 AI Agent 全自动做出高审美电影感 3:4 竖屏读书带货短视频**  
> 选书核书 → 情绪定调 → 口播写稿 → 配音对时 → 35mm 胶片分镜生图 → 书封快闪卡点片头 → 三轨自动混音 → 竖/横双封与发布文案，全流程开源可复现。

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Agent Skill](https://img.shields.io/badge/Agent-Skill-blueviolet.svg)](SKILL.md)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](#快速开始)
[![FFmpeg](https://img.shields.io/badge/Render-FFmpeg-orange.svg)](#快速开始)

---

## 🎬 成片展示（实测作品：《简·爱》）

以下是直接对 Agent 发送一句 **`「帮我做一期《简·爱》」`** 后全自动产出的 43 秒无水印成品（`1080×1440 / 30fps / -13.1 LUFS`）：

### 片头动态预览（双层画中画滑入 → 亮闪主题词 → 极速书墙翻书卡点 → 目标书封锁定）

<p align="center">
  <img src="showcase/jane-eyre-preview.gif" alt="《简·爱》片头动态预览" width="320" />
</p>

> 🔊 **完整 43 秒有声成片**：点击查看/下载 [`showcase/jane-eyre-demo.mp4`](showcase/jane-eyre-demo.mp4)

### 全片四阶段分镜实拍（片头钩子 → 书封锁定 → 电影感双语正文 → 原著书摘末卡）

![《简·爱》全片四阶段分镜实拍](showcase/jane-eyre-storyboard.jpg)

### 自动生成的无水印双封面（3:4 竖封 + 4:3 横封）

| 3:4 竖版封面（抖音 / 小红书） | 4:3 横版封面（信息流 / 备选） |
| :---: | :---: |
| <img src="showcase/jane-eyre-cover-3x4.jpg" alt="简爱3比4竖封" width="260" /> | <img src="showcase/jane-eyre-cover-4x3.jpg" alt="简爱4比3横封" width="340" /> |

---

## ✨ 核心特性

- **开机自动体检，小白免折腾环境**：首次触发先跑 `scripts/doctor.py` 检查 Python 依赖、FFmpeg、字体与内置素材，缺项由 Agent 征得同意后代装。
- **三级核书，绝不瞎编书名与“伪名言”**：优先接入微信读书 `weread-skills`，次选联网交叉核实权威译本与逐字原著引文，冷门书查不到则暂停向用户确认。
- **先定情绪再写稿，干掉 AI 作文腔**：内置 5 类主情绪定调卡与两套口播模板（锋利共鸣 4 段式 150–175 字 / 温柔托举 7 段式 220–260 字），强制通过「遮书名测试」与「换书名测试」。
- **三通道灵活配音**：支持 MiniMax API 10 秒全自动配音、MiniMax 网页端免费额度（每月免费 10,000 声贝，够发 20+ 条）一键复制卡，或直接接收本地开源 TTS（VoxCPM2 / Qwen-TTS / IndexTTS）及真人录音。
- **35mm 电影感四景别防撞车**：内置景别矩阵，防止 AI 连画 4 张雷同背影；纯文本 Agent 环境自动导出中英文提示词清单，并支持搭配 Pexels 免费无版权素材。
- **毫秒级片头卡点与母带级三轨混音**：根据配音真实停顿自动计算书墙翻页张数与锁封拍点；内置 25 本经典真实书封库、3 首氛围底乐与真实翻书/锁封音效，人声自动响度校准、底乐精准避让，渲染完自动输出核验图与 LUFS 质检。
- **支持书单无人值守自动化**：跑通单条后（约 15 分钟/条），可配合 `书单.md` 与定时任务实现每日自动去重出片，人工只需审核发布。

---

## 🚀 快速开始

### 方式一：命令行一键安装（推荐）

支持 Antigravity、Codex、Claude Code、Cursor 等兼容 Agent Skills 规范的工具：

```bash
npx skills add xhanzo-coder/e8-book-studio -g
```

### 方式二：手动克隆 / 下载 ZIP 安装

1. 克隆本仓库或点击右上角 **Code → Download ZIP** 解压；
2. 将整个 `e8-book-studio` 文件夹复制到你的 Agent 技能目录：
   - 全局目录：`~/.agents/skills/e8-book-studio/`
   - 或当前项目目录：`<你的项目>/.agents/skills/e8-book-studio/`

### 开始使用

安装完成后，在你的 Agent 对话框里直接发一句：

```text
帮我做一期《简·爱》的读书短视频
```

或者让它帮你选书：

```text
帮我挑一本适合做情绪共鸣的经典书，做一期读书视频
```

> Agent 会先运行 `scripts/doctor.py` 展示环境自检卡片与选题提案；如果你电脑还没装 Python 依赖或 FFmpeg，直接同意让 Agent 帮你装好即可。流程中设有 3 个确认闸口（选书确认 → 锁稿确认 → 配音确认），确认后再进入渲染，避免浪费积分。

---

## ⚙️ 可选增强配置（不配也能直接跑）

复制 `.env.example` 为 `.env` 按需填写（切勿将 `.env` 提交到公开仓库）：

| 模块 | 推荐方式 | 说明与入口 |
| --- | --- | --- |
| **1. 配音（优先推荐）** | MiniMax 网页端免费额度 / API | 网页端入口：<https://www.minimax.cn/audio/text-to-speech>（每月赠送 10,000 声贝，单条约 400 声贝，够发 20+ 条）<br>如需 10 秒全自动 API 配音，前往 <https://platform.minimaxi.com/> 获取 `MINIMAX_API_KEY` 写入 `.env`<br>也支持自备 **VoxCPM2 / Qwen-TTS / IndexTTS** 等本地开源模型或真人录音 |
| **2. 核书（长期日更推荐）** | 微信读书 `weread-skills` | 安装：`npx skills add Tencent/WeChatReading -g`<br>仓库：<https://github.com/Tencent/WeChatReading><br>获取 `WEREAD_API_KEY`：<https://weread.qq.com/r/weread-skills>（不装也能直接跑，默认走内置 20 本书单＋联网交叉核实） |
| **3. 画面素材** | 内置生图 / Pexels 免费素材 | Antigravity / Codex 等自带生图能力的工具会自动并行生成 5 张电影感分镜图<br>无生图能力时，会导出提示词清单，也可前往免费无版权素材站 **Pexels**（<https://www.pexels.com/>）挑高清静图或视频片段放入 `素材/` |

---

## 📂 仓库目录结构

```text
e8-book-studio/
├── SKILL.md                    # Agent Skill 主指令（开机自检 + 5步状态机 + 无人值守模式）
├── .env.example                # 可选环境变量模板（MiniMax / WeRead）
├── assets/
│   ├── bgm/                    # 内置 3 首情绪纯音乐底乐（calm_fate / urban_rain / lyrical_horizon）
│   ├── book_covers/            # 内置 25 本经典真实书封库（支持 scripts/add_book_cover.py 自动扩展）
│   ├── hooks/                  # 内置 2 套可复用 16:9 片头母版
│   └── sfx/                    # 真实翻书声（book_flick.wav）与锁封声（book_snap.wav）
├── config/                     # 书封索引、片头库、配乐库与 MiniMax 音色配置
├── references/                 # 爆款书单、情绪口播 SOP、视觉景别矩阵、project.json Schema 与发布规范
├── scripts/
│   ├── doctor.py               # 一键环境与内置资产自检
│   ├── tts_minimax.py          # MiniMax API 配音 & 任意音频毫秒级停顿分析
│   ├── add_book_cover.py       # 自动抓取真实出版社书封并永久入库（免 API Key）
│   ├── render_video.py         # 参数化视频渲染引擎（片头快闪、缓推运镜、双语字幕、三轨响度母带）
│   └── render_covers.py        # 3:4 竖封与 4:3 横封无水印双封生成器
└── showcase/                   # 《简·爱》实测成片、动图预览、四阶段分镜与双封面展示
```

---

## 📄 License

本项目基于 [MIT License](LICENSE) 开源，欢迎 Star、Fork 和二次定制。
