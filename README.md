# B1 Visual Coding 网页游戏 · 打砖块 · 中等

一道数据采集题：给定参考图、自然语言需求，用代码交付可运行、可交互的网页作品。本题的场景是打砖块。

## 目录

```
task/
├── 01-brief/需求原文.md          原始需求：规则、键位、需求 R1–R8、场地与数值总表
├── 02-inputs/参考图-布局.svg     输入素材：自绘布局参考图
├── 03-reference/                 参考成品：零构建的一页打砖块（index.html、src/、assets/、README.md）
├── 04-rubric/rubric.md           验收 rubric：视觉 3 条、功能 4 条、定量 3 条
├── 04-rubric/check.py            自动判定脚本
└── 05-licenses/来源与授权.md     素材与代码的来源和授权
```

## 运行参考成品

- 双击 `task/03-reference/index.html`。
- 或在仓库根目录运行 `python -m http.server 4173 --directory task/03-reference`，然后打开 `http://127.0.0.1:4173/`。

操作：← → 或鼠标移动挡板，空格发球，R 重开本关。

## 运行判定

```
cd task
python 04-rubric/check.py
```

需要 Python 3 与 Playwright 的 Chromium（`pip install playwright` 后 `playwright install chromium`）。脚本逐条输出 pass/fail 与实测值，全部通过时退出码为 0。

## 授权

见 `task/05-licenses/来源与授权.md`：素材与代码均为本单自绘、自写，授权委托方用于 AI 模型训练与评测，允许改写加工。
