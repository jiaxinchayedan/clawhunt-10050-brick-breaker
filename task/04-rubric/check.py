#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
打砖块 · 判据自动判定脚本

用法（在 task/ 目录下）：
    python 04-rubric/check.py

做了什么：
  1. 结构断言 S1–S7：四部分目录与文件清单、参考图标注、需求原文 R1–R8 与数值总表、rubric 构成、
     R 与判据双向覆盖、授权登记、选题段与页面标题一致。
  2. 运行断言：rubric.md 的 10 条判据（V1–V3、F1–F4、Q1–Q3）在 file:// 与本地服务两种打开方式下各测一次，
     另有 E1 控制台无 error、E2 无外部请求、E3 gameState 五字段只读快照。
  3. 输出每条断言的 pass/fail 与实测值；全部通过时退出码 0，否则 1。

判定方式：
  - 扣命、得分、挡板跟随、发球、R 键：Playwright 发真实的按键与鼠标事件，事件后实时轮询 window.gameState
    到条件成立再判定，不用固定睡眠时长当判据，不卡帧率与毫秒。
  - 按键位移量与边界、清空三关、五处反弹：用页面给判定脚本留的步进接口 window.brickTest（pause 加 step(n)）按 1/60 秒
    固定步长推进。step(n) 调用的就是页面自己的 step()；接口只能摆球和推进，没有 score、lives、
    level、status 的写口。
  - 另用步进把三次落出重做一遍，核对与实时轮询的结果一致。
  - 本地服务用 Python 标准库 http.server（ThreadingHTTPServer，绑定 127.0.0.1 的随机空闲端口，
    服务 03-reference/ 目录），与 README 里的 python -m http.server 4173 --directory 03-reference 同源。
  - 输出只含判定结果与确定的实测值，不打印时间、端口、绝对路径、浏览器版本；异常只打印异常类型。

依赖：Python 3、playwright（pip install playwright 后 playwright install chromium）。
"""

import math
import re
import sys
import threading
import time
import xml.etree.ElementTree as ET
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

try:
    from playwright.sync_api import sync_playwright
    PLAYWRIGHT_IMPORT_ERROR = None
except Exception as exc:  # noqa: BLE001
    sync_playwright = None
    PLAYWRIGHT_IMPORT_ERROR = type(exc).__name__

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding='utf-8', newline='\n')
    except Exception:  # noqa: BLE001
        pass

TASK = Path(__file__).resolve().parent.parent
BRIEF = TASK / '01-brief' / '需求原文.md'
INPUTS = TASK / '02-inputs'
REF = TASK / '03-reference'
RUBRIC = TASK / '04-rubric' / 'rubric.md'
LICENSE = TASK / '05-licenses' / '来源与授权.md'
SVG = INPUTS / '参考图-布局.svg'

EXPECTED_FILES = [
    '01-brief/需求原文.md',
    '02-inputs/参考图-布局.svg',
    '03-reference/index.html',
    '03-reference/src/game.js',
    '03-reference/src/levels.js',
    '03-reference/assets/style.css',
    '03-reference/README.md',
    '04-rubric/rubric.md',
    '04-rubric/check.py',
    '05-licenses/来源与授权.md',
]
PARTS = ['01-brief', '02-inputs', '03-reference', '04-rubric']
CRITERIA = ['V1', 'V2', 'V3', 'F1', 'F2', 'F3', 'F4', 'Q1', 'Q2', 'Q3']
RUNTIME_IDS = CRITERIA + ['E1', 'E2', 'E3']
NAMES = {
    'V1': '布局', 'V2': '画面', 'V3': '提示',
    'F1': '挡板', 'F2': '球', 'F3': '关卡', 'F4': '命数与重开',
    'Q1': '得分', 'Q2': '三关递进', 'Q3': '砖块计数',
    'E1': '控制台', 'E2': '外部请求', 'E3': '状态快照',
}
S_NAMES = {
    'S1': '目录与文件清单', 'S2': '需求原文 R1–R8 与数值总表', 'S3': 'rubric 构成',
    'S4': 'R 与判据双向覆盖', 'S5': '授权登记', 'S6': '选题段与页面标题', 'S7': '参考图标注',
}
R_KEYWORDS = {
    1: ['挡板', '边界'], 2: ['空格发球', '球速'], 3: ['挡板', '砖块', '墙', '反弹'],
    4: ['砖块阵型', '行数'], 5: ['得分'], 6: ['命数', '判负'], 7: ['清空过关', '三关递进'],
    8: ['R 键重开', '操作指引'],
}
SELF_NOTE = '本需求为自拟委托，不是真实委托脱敏；规则、关卡阵型与数值均为本单自拟'
SCENE_LINE = '【本单场景】打砖块；难度：中等。'

# ---------- 判定用的页面表达式 ----------
READY_JS = ("() => !!(window.gameState && window.brickTest && document.getElementById('game') "
            "&& document.getElementById('hud') && document.getElementById('message') "
            "&& document.getElementById('hint'))")
STATE_JS = """() => {
  const s = window.gameState, t = window.brickTest;
  const num = id => parseInt(document.getElementById(id).textContent, 10);
  return {
    score: s.score, lives: s.lives, levelIndex: s.levelIndex, bricksLeft: s.bricksLeft, status: s.status,
    hudScore: num('hud-score'), hudLives: num('hud-lives'), hudLevel: num('hud-level'),
    ball: t.ball(), paddle: t.paddle(), level: t.level(),
    message: document.getElementById('message').textContent
  };
}"""
LAYOUT_JS = """() => {
  const box = el => { const r = el.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; };
  const de = document.documentElement;
  const canvas = document.getElementById('game');
  return {
    scrollWidth: de.scrollWidth, clientWidth: de.clientWidth, clientHeight: de.clientHeight,
    hud: box(document.getElementById('hud')), canvas: box(canvas),
    hint: box(document.getElementById('hint')), message: box(document.getElementById('message')),
    canvasW: canvas.width, canvasH: canvas.height,
    hintText: document.getElementById('hint').textContent,
    title: document.title
  };
}"""
PIXELS_JS = """(points) => {
  const c = document.getElementById('game');
  const img = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
  return points.map(([x, y]) => {
    const i = (Math.round(y) * c.width + Math.round(x)) * 4;
    return '#' + [img[i], img[i + 1], img[i + 2]].map(v => v.toString(16).padStart(2, '0')).join('');
  });
}"""
FROZEN_JS = """() => {
  const s = window.gameState;
  const keys = Object.keys(s).sort().join(',');
  const before = s.score;
  let threw = false;
  try { (function () { 'use strict'; s.score = 999; })(); } catch (e) { threw = true; }
  return { frozen: Object.isFrozen(s), keys, before, after: window.gameState.score, threw };
}"""
PADDLE_X_JS = "() => window.brickTest.paddle().x"
BALL_Y_JS = "() => window.brickTest.ball().y"
BALL_JS = "() => window.brickTest.ball()"
TEST_METHODS_JS = "() => Object.keys(window.brickTest).sort().join(',')"
TEST_METHODS = 'ball,bricks,level,paddle,pause,placeBall,resume,step'
BRICKS_JS = "() => window.brickTest.bricks()"
LOWEST_JS = """() => {
  const alive = window.brickTest.bricks().filter(k => k.alive);
  if (!alive.length) return null;
  alive.sort((a, b) => (b.y - a.y) || (b.x - a.x));
  return alive[0];
}"""
BREAK_JS = """([x, y]) => {
  const t = window.brickTest;
  const before = window.gameState.score;
  if (!t.placeBall(x, y, 0, -1)) return false;
  for (let i = 0; i < 8; i++) {
    t.step(1);
    if (window.gameState.score > before) return true;
  }
  return false;
}"""
PAUSE_JS = "() => window.brickTest.pause()"
RESUME_JS = "() => window.brickTest.resume()"
STEP_JS = "(n) => window.brickTest.step(n)"
PLACE_JS = "([x, y, dx, dy]) => window.brickTest.placeBall(x, y, dx, dy)"
GAME_STATE_JS = "() => window.gameState"


def hud_ok(st):
    return st['hudScore'] == st['score'] and st['hudLives'] == st['lives'] and st['hudLevel'] == st['levelIndex'] + 1


def box_text(b):
    return '(%d,%d,%d,%d)' % (round(b['x']), round(b['y']), round(b['w']), round(b['h']))


def box_visible(b, vw=1280, vh=720):
    return (b['w'] > 0 and b['h'] > 0 and b['x'] >= 0 and b['y'] >= 0
            and b['x'] + b['w'] <= vw + 0.01 and b['y'] + b['h'] <= vh + 0.01)


# ---------- 需求原文的数值总表 ----------
def parse_facts():
    """从需求原文读出判定要用的取值；缺项记进 errors。"""
    errors = []
    facts = {}
    try:
        text = BRIEF.read_text(encoding='utf-8')
    except Exception:  # noqa: BLE001
        return facts, ['需求原文不可读']
    table = {}
    for line in text.splitlines():
        m = re.match(r'^\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|$', line)
        if m and not set(m.group(1)) <= set('-: '):
            table[m.group(1)] = m.group(2)

    def grab(key, pattern, cast=float, n=1):
        if key not in table:
            errors.append(key)
            return None
        m = re.search(pattern, table[key])
        if not m:
            errors.append(key)
            return None
        vals = [cast(g) for g in m.groups()]
        return vals[0] if n == 1 else vals

    def hexcolor(key):
        if key not in table:
            errors.append(key)
            return None
        m = re.fullmatch(r'\s*(#[0-9a-fA-F]{6})\s*', table[key])
        if not m:
            errors.append(key)
            return None
        return m.group(1).lower()

    facts['W'], facts['H'] = (grab('画布', r'(\d+)\s*×\s*(\d+)', int, 2) or (None, None))
    facts['paddle_w'], facts['paddle_h'], facts['paddle_top'] = (
        grab('挡板', r'宽\s*(\d+)、高\s*(\d+)，上沿距画布顶\s*(\d+)', int, 3) or (None, None, None))
    facts['paddle_speed'] = grab('挡板速度', r'(\d+)\s*像素/步', int)
    facts['ball_r'] = grab('球', r'半径\s*(\d+)', int)
    facts['launch_deg'] = grab('发球方向', r'偏右\s*(\d+)°', float)
    facts['max_bounce_deg'] = grab('挡板出球最大偏角', r'(\d+)°', float)
    facts['brick_w'], facts['brick_h'], facts['brick_gap'], facts['cols'], facts['brick_top'] = (
        grab('砖块', r'宽\s*(\d+)、高\s*(\d+)、间隙\s*(\d+)，(\d+)\s*列，顶边距画布顶\s*(\d+)', int, 5)
        or (None, None, None, None, None))
    if '砖块行色（自上而下）' not in table:
        errors.append('砖块行色（自上而下）')
        facts['colors'] = []
    else:
        facts['colors'] = [c.lower() for c in re.findall(r'#[0-9a-fA-F]{6}', table['砖块行色（自上而下）'])]
        if not facts['colors']:
            errors.append('砖块行色（自上而下）')
    facts['bg'] = hexcolor('场地底色')
    facts['paddle_color'] = hexcolor('挡板色')
    facts['ball_color'] = hexcolor('球色')
    facts['score_per_brick'] = grab('每块得分', r'(\d+)', int)
    facts['lives'] = grab('开局命数', r'(\d+)', int)

    levels = []
    for name in ('第一关', '第二关', '第三关'):
        m = re.search(r'\|\s*' + name + r'\s*\|\s*(\d+)\s*行\s*(\d+)\s*块，球速\s*([\d.]+)\s*像素/步\s*\|', text)
        if not m:
            errors.append(name)
            continue
        levels.append({'name': name, 'rows': int(m.group(1)), 'bricks': int(m.group(2)), 'speed': float(m.group(3))})
    facts['levels'] = levels

    layouts = []
    for block in re.findall(r'```\n((?:[#.\n]+))```', text):
        layouts.append([row for row in block.strip('\n').split('\n') if row])
    facts['layouts'] = layouts
    if len(layouts) != 3:
        errors.append('三关阵型')
    else:
        for i, lv in enumerate(levels):
            if len(layouts[i]) != lv['rows'] or sum(r.count('#') for r in layouts[i]) != lv['bricks']:
                errors.append(lv['name'] + '阵型与数值总表不一致')
    return facts, errors


# ---------- 结构断言 ----------
def parse_rubric():
    rows = []
    for line in RUBRIC.read_text(encoding='utf-8').splitlines():
        if not line.startswith('|'):
            continue
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if len(cells) != 6 or not re.fullmatch(r'[VFQ]\d', cells[0]):
            continue
        rows.append({'id': cells[0], 'group': cells[1], 'req': cells[2],
                     'criterion': cells[3], 'method': cells[4], 'pass': cells[5]})
    return rows


def structural_checks(facts, fact_errors):
    out = []  # (id, ok, detail)

    # S1 目录与文件清单
    dirs_ok = all((TASK / d).is_dir() for d in PARTS) and (TASK / '05-licenses').is_dir()
    actual = sorted(p.relative_to(TASK).as_posix() for p in TASK.rglob('*') if p.is_file())
    missing = [f for f in EXPECTED_FILES if f not in actual]
    extra = [f for f in actual if f not in EXPECTED_FILES]
    try:
        root_files = sorted(p.name for p in TASK.parent.iterdir() if p.is_file())
    except Exception:  # noqa: BLE001
        root_files = []
    root_ok = root_files == ['.gitattributes', 'README.md']
    out.append(('S1', dirs_ok and not missing and not extra and root_ok,
                '四部分=%s 05-licenses=%s 文件=%d/%d 缺=%d 多余=%d 根目录=%d/2' % (
                    '齐全' if dirs_ok else '缺', '有' if (TASK / '05-licenses').is_dir() else '无',
                    len(EXPECTED_FILES) - len(missing), len(EXPECTED_FILES), len(missing), len(extra),
                    len(root_files) if root_ok else 0)))

    # S2 需求原文 R1–R8 与数值总表
    try:
        brief = BRIEF.read_text(encoding='utf-8')
    except Exception:  # noqa: BLE001
        brief = ''
    head = '\n'.join(brief.splitlines()[:6])
    note_ok = SELF_NOTE in head
    parts = re.split(r'^###\s*R(\d)\s+', brief, flags=re.M)
    ids, title_ok, body_ok = [], True, True
    for i in range(1, len(parts) - 1, 2):
        num = int(parts[i])
        body = parts[i + 1]
        ids.append(num)
        title = body.split('\n', 1)[0]
        title_ok = title_ok and all(k in title for k in R_KEYWORDS.get(num, []))
        body_ok = body_ok and '\n- ' in body
    ids_ok = ids == list(range(1, 9))
    out.append(('S2', note_ok and ids_ok and title_ok and body_ok and not fact_errors,
                '自拟声明=%s 编号=%s 标题=%s 正文=%s 数值总表=%s' % (
                    '有' if note_ok else '无', ','.join('R%d' % n for n in ids),
                    '%d/8' % len(ids) if title_ok else '不符', '%d/8' % len(ids) if body_ok else '缺',
                    '可解析' if not fact_errors else '缺项:' + ','.join(fact_errors))))

    # S3 rubric 构成
    try:
        rows = parse_rubric()
    except Exception:  # noqa: BLE001
        rows = []
    row_ids = [r['id'] for r in rows]
    gv = sum(1 for r in rows if r['group'] == '视觉')
    gf = sum(1 for r in rows if r['group'] == '功能')
    gq = sum(1 for r in rows if r['group'] == '定量')
    with_method = sum(1 for r in rows if r['method'])
    with_pass = sum(1 for r in rows if r['pass'])
    out.append(('S3', row_ids == CRITERIA and (gv, gf, gq) == (3, 4, 3) and with_method == 10 and with_pass == 10,
                '判据=%d 视觉=%d 功能=%d 定量=%d 判定办法=%d/10 达标条件=%d/10' % (
                    len(rows), gv, gf, gq, with_method, with_pass)))

    # S4 R 与判据双向覆盖
    r2c = {'R%d' % n: [] for n in range(1, 9)}
    c2r = {}
    for r in rows:
        rs = sorted(set(re.findall(r'R[1-8]', r['req'])), key=lambda s: int(s[1:]))
        c2r[r['id']] = rs
        for rr in rs:
            r2c[rr].append(r['id'])
    cover_ok = all(r2c.values()) and all(c2r.values())
    out.append(('S4', cover_ok,
                'R→判据 %s；判据→R %s' % (
                    ' '.join('%s=%s' % (k, ','.join(v)) for k, v in r2c.items()),
                    ' '.join('%s=%s' % (k, ','.join(v)) for k, v in c2r.items()))))

    # S5 授权登记
    try:
        lic = LICENSE.read_text(encoding='utf-8')
    except Exception:  # noqa: BLE001
        lic = ''
    files = sorted(p.relative_to(TASK).as_posix() for d in (INPUTS, REF) for p in d.rglob('*') if p.is_file())
    registered = sum(1 for f in files if f in lic)
    phrases = ['本单样本许可', 'AI 模型训练与评测', '允许改写加工', '不转售', '不向第三方再分发',
               '自绘', '自写', '系统字体', '不用第三方运行时库']
    phrase_ok = all(p in lic for p in phrases)
    cc_by = bool(re.search(r'cc\s*by', lic, re.I))
    out.append(('S5', registered == len(files) and len(files) > 0 and phrase_ok and not cc_by,
                '登记=%d/%d 本单样本许可=%s 必备表述=%s 署名类许可字样=%s' % (
                    registered, len(files), '有' if '本单样本许可' in lic else '无',
                    '齐全' if phrase_ok else '缺', '无' if not cc_by else '有')))

    # S6 选题段与页面标题
    try:
        html = (REF / 'index.html').read_text(encoding='utf-8')
    except Exception:  # noqa: BLE001
        html = ''
    m = re.search(r'<title>([^<]*)</title>', html)
    title = m.group(1) if m else ''
    scene_ok = SCENE_LINE in brief
    t_scene = '打砖块' in title
    t_type = 'Visual Coding 网页游戏' in title
    t_level = '中等' in title
    out.append(('S6', scene_ok and t_scene and t_type and t_level,
                '选题句=%s 标题含场景/题型/难度=%s/%s/%s 标题=%s' % (
                    '有' if scene_ok else '无', '是' if t_scene else '否', '是' if t_type else '否',
                    '是' if t_level else '否', title)))

    # S7 参考图标注
    svg_ok = False
    root = None
    marks = {'画布800×600': False, '砖块8列5行': False, '挡板宽120': False, '顶栏': False}
    try:
        root = ET.fromstring(SVG.read_text(encoding='utf-8'))
        # 只看图上画出来的标注（<text> 元素），不看 <title> 与 <desc> 里的说明文字
        text = ''.join(''.join(el.itertext()) for el in root.iter('{http://www.w3.org/2000/svg}text'))
        marks = {
            '画布800×600': '800' in text and '600' in text,
            '砖块8列5行': '8 列' in text and '5 行' in text,
            '挡板宽120': '120' in text,
            '顶栏': '顶栏' in text,
        }
        svg_ok = all(marks.values())
    except Exception:  # noqa: BLE001
        pass
    out.append(('S7', svg_ok, 'XML=%s %s' % (
        '合法' if root is not None else '不合法',
        ' '.join('%s=%s' % (k, '有' if v else '无') for k, v in marks.items()))))
    return out, title


# ---------- 运行断言 ----------
class ModeRun:
    def __init__(self, mode, browser, facts, title):
        self.mode = mode
        self.browser = browser
        self.f = facts
        self.title = title
        self.subs = {}
        self.page = None
        self.context = None
        self.console_errors = []
        self.requests = []
        self.layout = None
        self.origin = ''

    def chk(self, cid, label, ok, measured=''):
        self.subs.setdefault(cid, []).append((label, bool(ok), measured))

    def evaluate(self, expr, arg=None):
        if arg is None:
            return self.page.evaluate(expr)
        return self.page.evaluate(expr, arg)

    def wait_until(self, expr, pred, timeout=30.0, arg=None):
        deadline = time.monotonic() + timeout
        while True:
            value = self.evaluate(expr, arg)
            if pred(value):
                return value, True
            if time.monotonic() >= deadline:
                return value, False
            time.sleep(0.02)

    def settle(self, pred=None, timeout=15.0):
        def ok(st):
            return (pred is None or pred(st)) and hud_ok(st)
        st, _ = self.wait_until(STATE_JS, ok, timeout)
        return st

    def mouse_x(self, cx):
        box = self.layout['canvas']
        self.page.mouse.move(box['x'] + cx * (box['w'] / self.f['W']), box['y'] + box['h'] / 2)

    def open(self, url):
        self.context = self.browser.new_context(viewport={'width': 1280, 'height': 720}, device_scale_factor=1)
        self.page = self.context.new_page()
        self.page.set_default_timeout(60000)
        self.page.on('console', lambda m: self.console_errors.append(m.text) if m.type == 'error' else None)
        self.page.on('pageerror', lambda e: self.console_errors.append('pageerror'))
        self.page.on('request', lambda r: self.requests.append(r.url))
        self.page.goto(url, wait_until='load', timeout=60000)
        _, ready = self.wait_until(READY_JS, lambda v: v is True, 30.0)
        if not ready:
            raise RuntimeError('page not ready')
        self.layout = self.evaluate(LAYOUT_JS)

    # --- V1 布局 ---
    def v1(self):
        lay = self.layout
        hud, cv, hint = lay['hud'], lay['canvas'], lay['hint']
        no_hscroll = lay['scrollWidth'] <= lay['clientWidth']
        disjoint = (hud['y'] + hud['h'] <= cv['y'] + 0.01 or cv['y'] + cv['h'] <= hud['y'] + 0.01
                    or hud['x'] + hud['w'] <= cv['x'] + 0.01 or cv['x'] + cv['w'] <= hud['x'] + 0.01)
        self.chk('V1', '无横向滚动', no_hscroll,
                 'scrollWidth=%d clientWidth=%d' % (lay['scrollWidth'], lay['clientWidth']))
        self.chk('V1', '同屏可见', box_visible(hud) and box_visible(cv) and box_visible(hint),
                 '顶栏=%s 画布=%s 指引=%s' % (box_text(hud), box_text(cv), box_text(hint)))
        self.chk('V1', '包围盒不相交', disjoint, '相交=%s' % ('否' if disjoint else '是'))

    # --- V2 画面 ---
    def v2(self):
        f, lay = self.f, self.layout
        W, H = f['W'], f['H']
        size_ok = (lay['canvasW'] == W and lay['canvasH'] == H
                   and abs(lay['canvas']['w'] - W) < 0.01 and abs(lay['canvas']['h'] - H) < 0.01)
        self.chk('V2', '画布尺寸', size_ok, '画布=%d×%d' % (lay['canvasW'], lay['canvasH']))
        st = self.settle()
        bricks = self.evaluate(BRICKS_JS)
        grid = {(k['row'], k['col']): k for k in bricks}
        centers = [[k['x'] + k['w'] / 2, k['y'] + k['h'] / 2] for k in bricks]
        expect = [f['colors'][k['row'] % len(f['colors'])] for k in bricks]
        hgap, vgap = [], []
        for k in bricks:
            nb = grid.get((k['row'], k['col'] + 1))
            if nb:
                hgap.append([k['x'] + k['w'] + (nb['x'] - k['x'] - k['w']) / 2, k['y'] + k['h'] / 2])
            nb = grid.get((k['row'] + 1, k['col']))
            if nb:
                vgap.append([k['x'] + k['w'] / 2, k['y'] + k['h'] + (nb['y'] - k['y'] - k['h']) / 2])
        pad, ball = st['paddle'], st['ball']
        pts = centers + hgap + vgap + [[pad['x'] + pad['w'] / 2, pad['y'] + pad['h'] / 2], [ball['x'], ball['y']]]
        px = self.evaluate(PIXELS_JS, pts)
        n, nh, nv = len(bricks), len(hgap), len(vgap)
        c_ok = sum(1 for i in range(n) if px[i] == expect[i])
        h_ok = sum(1 for c in px[n:n + nh] if c == f['bg'])
        v_ok = sum(1 for c in px[n + nh:n + nh + nv] if c == f['bg'])
        pad_ok = px[-2] == f['paddle_color']
        ball_ok = px[-1] == f['ball_color']
        rows = len(set(k['row'] for k in bricks))
        cols = len(set(k['col'] for k in bricks))
        self.chk('V2', '砖块阵型', n == f['levels'][0]['bricks'] and rows == f['levels'][0]['rows'] and cols == f['cols'],
                 '砖块=%d 行=%d 列=%d status=%s' % (n, rows, cols, st['status']))
        self.chk('V2', '砖心取色', c_ok == n and n > 0, '砖心=%d/%d' % (c_ok, n))
        self.chk('V2', '缝隙取底色', h_ok == nh and v_ok == nv, '横向缝隙=%d/%d 纵向缝隙=%d/%d' % (h_ok, nh, v_ok, nv))
        self.chk('V2', '挡板与球', pad_ok and ball_ok, '挡板=%s 球=%s' % ('是' if pad_ok else '否', '是' if ball_ok else '否'))

    # --- V3 提示（ready 状态部分） ---
    def v3_ready(self):
        lay = self.evaluate(LAYOUT_JS)
        st = self.settle()
        hint = lay['hintText']
        keys_ok = all(k in hint for k in ('方向键', '鼠标', '空格', 'R'))
        self.chk('V3', '操作指引', keys_ok and box_visible(lay['hint']), '指引=%s' % hint)
        self.chk('V3', '发球提示', '按空格发球' in st['message'] and box_visible(lay['message']),
                 '提示=%s' % st['message'])

    # --- E3 状态快照 ---
    def e3(self):
        r = self.evaluate(FROZEN_JS)
        keys = 'bricksLeft,levelIndex,lives,score,status'
        same = r['before'] == r['after']
        title_ok = self.layout['title'] == self.title
        self.chk('E3', '只读快照', r['frozen'] and r['keys'] == keys and same and title_ok,
                 '冻结=%s 字段=%s 写入后不变=%s 标题一致=%s' % (
                     '是' if r['frozen'] else '否', r['keys'], '是' if same else '否', '是' if title_ok else '否'))
        methods = self.evaluate(TEST_METHODS_JS)
        self.chk('E3', '判定接口方法', methods == TEST_METHODS, '方法=%s' % methods)

    # --- F3 初始快照 ---
    def initial(self):
        f = self.f
        st = self.settle()
        lv, l0 = st['level'], f['levels'][0]
        n_hash = sum(r.count('#') for r in f['layouts'][0])
        ok = (st['score'] == 0 and st['lives'] == f['lives'] and st['levelIndex'] == 0
              and st['bricksLeft'] == l0['bricks'] and st['bricksLeft'] == n_hash and st['status'] == 'ready'
              and hud_ok(st) and lv['cols'] == f['cols'] and lv['rows'] == l0['rows'] and lv['layout'] == f['layouts'][0])
        self.chk('F3', '初始快照', ok,
                 'score=%d lives=%d levelIndex=%d bricksLeft=%d status=%s cols=%d rows=%d 阵型#=%d 阵型与需求原文一致=%s' % (
                     st['score'], st['lives'], st['levelIndex'], st['bricksLeft'], st['status'],
                     lv['cols'], lv['rows'], n_hash, '是' if lv['layout'] == f['layouts'][0] else '否'))
        # 砖块几何：全部砖块同尺寸，首行顶边、横向与纵向间距、挡板高按数值总表
        bricks = self.evaluate(BRICKS_JS)
        xs = sorted(set(k['x'] for k in bricks))
        ys = sorted(set(k['y'] for k in bricks))
        want_dx = f['brick_w'] + f['brick_gap']
        want_dy = f['brick_h'] + f['brick_gap']
        geo_ok = (all(k['w'] == f['brick_w'] and k['h'] == f['brick_h'] for k in bricks)
                  and ys[0] == f['brick_top'] and len(xs) == f['cols'] and len(ys) == l0['rows']
                  and all(abs((b - a) - want_dx) < 1e-9 for a, b in zip(xs, xs[1:]))
                  and all(abs((b - a) - want_dy) < 1e-9 for a, b in zip(ys, ys[1:]))
                  and st['paddle']['w'] == f['paddle_w'] and st['paddle']['h'] == f['paddle_h'])
        self.chk('F3', '砖块几何', geo_ok,
                 '砖宽=%d 砖高=%d 首行y=%d 横距=%d 纵距=%d 挡板=%d×%d' % (
                     bricks[0]['w'], bricks[0]['h'], ys[0], xs[1] - xs[0], ys[1] - ys[0],
                     st['paddle']['w'], st['paddle']['h']))

    # --- F1 挡板 ---
    def f1(self):
        p, f = self.page, self.f
        right = f['W'] - f['paddle_w']
        for cx, want in ((400, 340), (300, 240), (2, 0), (797, right), (500, 440)):
            self.mouse_x(cx)
            x, ok = self.wait_until(PADDLE_X_JS, lambda v, want=want: abs(v - want) <= 1.0)
            self.chk('F1', '鼠标x=%d' % cx, ok, '挡板x=%.1f' % x)
        p.keyboard.down('ArrowLeft')
        _, moved = self.wait_until(PADDLE_X_JS, lambda v: v < 439)
        p.keyboard.up('ArrowLeft')
        self.chk('F1', '实时按键移动', moved, '按住左键后挡板左移=%s' % ('是' if moved else '否'))

        self.evaluate(PAUSE_JS)
        st = self.settle()
        self.chk('F1', '挡板尺寸', st['paddle']['w'] == f['paddle_w'] and st['paddle']['y'] == f['paddle_top'],
                 '宽=%d 上沿y=%d' % (st['paddle']['w'], st['paddle']['y']))
        self.mouse_x(500)
        x0 = self.evaluate(PADDLE_X_JS)
        p.keyboard.down('ArrowRight')
        self.evaluate(STEP_JS, 5)
        p.keyboard.up('ArrowRight')
        x1 = self.evaluate(PADDLE_X_JS)
        self.chk('F1', '5步位移', abs((x1 - x0) - 5 * f['paddle_speed']) < 1e-6,
                 '按住右键5步位移=%+.1f' % (x1 - x0))
        p.keyboard.down('ArrowRight')
        self.evaluate(STEP_JS, 200)
        p.keyboard.up('ArrowRight')
        xr = self.evaluate(PADDLE_X_JS)
        p.keyboard.down('ArrowLeft')
        self.evaluate(STEP_JS, 200)
        p.keyboard.up('ArrowLeft')
        xl = self.evaluate(PADDLE_X_JS)
        self.chk('F1', '左右边界', abs(xr - right) < 1e-6 and abs(xl) < 1e-6, '长按右键x=%.1f 长按左键x=%.1f' % (xr, xl))
        p.keyboard.down('ArrowLeft')
        p.keyboard.down('ArrowRight')
        self.evaluate(STEP_JS, 5)
        p.keyboard.up('ArrowLeft')
        p.keyboard.up('ArrowRight')
        xb = self.evaluate(PADDLE_X_JS)
        self.chk('F1', '两键同按不动', abs(xb - xl) < 1e-6, '两键同按5步x=%.1f' % xb)
        self.mouse_x(400)

    # --- F2 球 ---
    def f2(self):
        p, f = self.page, self.f
        sp = f['levels'][0]['speed']
        r, W, H = f['ball_r'], f['W'], f['H']
        # 发球前：鼠标移动挡板，球跟着挡板走
        self.evaluate(RESUME_JS)
        st = self.settle()
        want_y = st['paddle']['y'] - st['ball']['r']
        self.mouse_x(300)
        b, follows = self.wait_until(BALL_JS, lambda v: abs(v['x'] - 300) < 1e-6 and abs(v['y'] - want_y) < 1e-6, 15.0)
        self.chk('F2', '发球前球随挡板', follows, '鼠标x=300 球x=%.1f 球y=%.1f' % (b['x'], b['y']))
        self.mouse_x(400)
        st = self.settle()
        y0 = st['ball']['y']
        p.keyboard.press('Space')
        st, launched = self.wait_until(STATE_JS, lambda s: s['status'] == 'playing', 15.0)
        self.chk('F2', '空格发球', launched and hud_ok(st), 'status=%s' % st['status'])
        self.evaluate(PAUSE_JS)
        st = self.settle()
        b = st['ball']
        speed = math.hypot(b['vx'], b['vy'])
        ang = math.degrees(math.atan2(b['vx'], -b['vy']))
        self.chk('F2', '发球球速', abs(speed - sp) <= 1e-3 and b['vy'] < 0 and abs(ang - f['launch_deg']) <= 0.01,
                 '球速=%.3f 偏角=%.2f°' % (speed, ang))
        p.keyboard.press('Space')
        b2 = self.settle()['ball']
        same = abs(b2['vx'] - b['vx']) < 1e-9 and abs(b2['vy'] - b['vy']) < 1e-9 and b2['y'] == b['y']
        self.chk('F2', '飞行中再按空格无效', same, '球速不变=%s' % ('是' if same else '否'))
        self.evaluate(RESUME_JS)
        _, moved = self.wait_until(BALL_Y_JS, lambda y: y < y0 - 12, 30.0)
        self.evaluate(PAUSE_JS)
        self.chk('F2', '实时推进', moved, '球离开发球点=%s' % ('是' if moved else '否'))

        def bounce(x, y, dx, dy, steps, axis, label):
            self.evaluate(PLACE_JS, [x, y, dx, dy])
            before = self.evaluate("() => window.brickTest.ball()")
            self.evaluate(STEP_JS, steps)
            after = self.evaluate("() => window.brickTest.ball()")
            s_after = math.hypot(after['vx'], after['vy'])
            flipped = after[axis] * before[axis] < 0
            inb = (after['x'] >= r - 1e-9 and after['x'] <= W - r + 1e-9
                   and after['y'] >= r - 1e-9 and after['y'] <= H + 1e-9)
            self.chk('F2', label, flipped and abs(s_after - sp) <= 1e-3 and inb,
                     '%s:%+.3f→%+.3f 球速=%.3f x=%.1f y=%.1f' % (
                         axis, before[axis], after[axis], s_after, after['x'], after['y']))

        bounce(r + 3, 320, -1, -0.4, 2, 'vx', '左墙')
        bounce(W - r - 3, 320, 1, -0.4, 2, 'vx', '右墙')
        bounce(400, r + 3, 0.5, -1, 3, 'vy', '上墙')

        st = self.settle()
        pcx = st['paddle']['x'] + st['paddle']['w'] / 2
        py = st['paddle']['y']
        half = f['paddle_w'] / 2
        for off, label in ((half / 2, '挡板'), (half + 2, '挡板边缘')):
            self.evaluate(PLACE_JS, [pcx + off, py - r - 2, 0, 1])
            self.evaluate(STEP_JS, 2)
            b = self.evaluate("() => window.brickTest.ball()")
            ang = math.degrees(math.atan2(b['vx'], -b['vy']))
            want = min(1.0, off / half) * f['max_bounce_deg']
            s_now = math.hypot(b['vx'], b['vy'])
            self.chk('F2', label, b['vy'] < 0 and abs(ang - want) <= 0.01 and abs(s_now - sp) <= 1e-3,
                     '击球点偏%.0f像素出球偏角=%.2f° 球速=%.3f' % (off, ang, s_now))

        k = self.evaluate(LOWEST_JS)
        before = self.settle()
        self.evaluate(PLACE_JS, [k['x'] + k['w'] / 2, k['y'] + k['h'] + r + 1, 0, -1])
        vy_before = self.evaluate("() => window.brickTest.ball().vy")
        self.evaluate(STEP_JS, 1)
        st = self.settle()
        b = st['ball']
        ok = (b['vy'] > 0 and st['score'] == before['score'] + f['score_per_brick']
              and st['bricksLeft'] == before['bricksLeft'] - 1 and st['lives'] == before['lives'])
        self.chk('F2', '砖块', ok, 'vy:%+.3f→%+.3f 得分+%d 剩余=%d' % (
            vy_before, b['vy'], st['score'] - before['score'], st['bricksLeft']))

        # 斜撞砖角：球心在砖的右下角外侧 5 像素处，沿 45° 斜向撞向砖角
        k = self.evaluate(LOWEST_JS)
        before = self.settle()
        corner_x, corner_y = k['x'] + k['w'], k['y'] + k['h']
        self.evaluate(PLACE_JS, [corner_x + 5, corner_y + 5, -1, -1])
        self.evaluate(STEP_JS, 1)
        st = self.settle()
        b = st['ball']
        s_now = math.hypot(b['vx'], b['vy'])
        ok = (st['bricksLeft'] == before['bricksLeft'] - 1 and st['score'] == before['score'] + f['score_per_brick']
              and b['vx'] > 0 and b['vy'] > 0 and abs(s_now - sp) <= 1e-3)
        self.chk('F2', '砖角斜撞', ok, '砖碎=%s vx=%+.3f vy=%+.3f 球速=%.3f 得分+%d' % (
            '是' if st['bricksLeft'] == before['bricksLeft'] - 1 else '否', b['vx'], b['vy'], s_now,
            st['score'] - before['score']))
        self.chk('F2', '反弹不掉命', st['lives'] == f['lives'], 'lives=%d' % st['lives'])

    # --- 击砖辅助 ---
    def break_n(self, n):
        r = self.f['ball_r']
        for _ in range(n):
            k = self.evaluate(LOWEST_JS)
            if k is None:
                raise RuntimeError('no brick left')
            ok = self.evaluate(BREAK_JS, [k['x'] + k['w'] / 2, k['y'] + k['h'] + r + 1])
            if not ok:
                raise RuntimeError('brick not broken')

    def clear_level(self):
        r = self.f['ball_r']
        start = self.evaluate(GAME_STATE_JS)['levelIndex']
        for _ in range(300):
            st = self.evaluate(GAME_STATE_JS)
            if st['levelIndex'] != start or st['bricksLeft'] == 0:
                return
            k = self.evaluate(LOWEST_JS)
            if k is None:
                return
            ok = self.evaluate(BREAK_JS, [k['x'] + k['w'] / 2, k['y'] + k['h'] + r + 1])
            if not ok:
                raise RuntimeError('brick not broken')
        raise RuntimeError('level not cleared')

    def launch(self):
        self.page.keyboard.press('Space')
        st, ok = self.wait_until(STATE_JS, lambda s: s['status'] == 'playing', 15.0)
        if not ok:
            raise RuntimeError('launch failed')
        self.evaluate(PAUSE_JS)
        return self.settle()

    def ball_on_paddle(self, st):
        pad, ball = st['paddle'], st['ball']
        return (abs(ball['x'] - (pad['x'] + pad['w'] / 2)) < 1e-6
                and abs(ball['y'] - (pad['y'] - ball['r'])) < 1e-6)

    # --- Q3 砖块计数 ---
    def q3(self, idx, name):
        f = self.f
        st = self.settle()
        if idx > 0:
            n_hash = sum(row.count('#') for row in f['layouts'][idx])
            self.chk('Q3', name + '开局', st['bricksLeft'] == n_hash and st['level']['layout'] == f['layouts'][idx],
                     'bricksLeft=%d 阵型#=%d' % (st['bricksLeft'], n_hash))
        if st['status'] == 'ready':
            self.launch()
        self.break_n(3)
        self.evaluate(PLACE_JS, [400, 500, 0, 0])
        self.evaluate(STEP_JS, 0)
        st = self.settle()
        bricks = self.evaluate(BRICKS_JS)
        pts = [[k['x'] + k['w'] / 2, k['y'] + k['h'] / 2] for k in bricks]
        px = self.evaluate(PIXELS_JS, pts)
        on = [c == f['colors'][k['row'] % len(f['colors'])] for k, c in zip(bricks, px)]
        count = sum(on)
        agree = all(on[i] == bricks[i]['alive'] for i in range(len(bricks)))
        self.chk('Q3', name + '像素计数', count == st['bricksLeft'] and agree,
                 '在场像素=%d bricksLeft=%d 逐块一致=%s' % (count, st['bricksLeft'], '是' if agree else '否'))

    # --- F4 第一关中途按 R ---
    def f4_restart_l1(self):
        p, f = self.page, self.f
        l0 = f['levels'][0]
        p.keyboard.press('r')
        st, ok = self.wait_until(
            STATE_JS,
            lambda s: s['status'] == 'ready' and s['lives'] == f['lives'] and s['bricksLeft'] == l0['bricks']
            and s['score'] == 0 and s['levelIndex'] == 0 and hud_ok(s), 15.0)
        self.chk('F4', '第一关中途按R', ok and self.ball_on_paddle(st),
                 'status=%s lives=%d bricksLeft=%d score=%d 球回挡板=%s' % (
                     st['status'], st['lives'], st['bricksLeft'], st['score'],
                     '是' if self.ball_on_paddle(st) else '否'))

    # --- F4 命数与失败判负 + Q1 得分（真实按键发球，实时轮询） ---
    def f4_lives(self):
        p, f = self.page, self.f
        lives0 = f['lives']
        per = f['score_per_brick']
        total0 = f['levels'][0]['bricks']
        self.evaluate(RESUME_JS)
        self.mouse_x(400)  # 挡板回到画布正中；发球后不再有任何输入
        real = []
        for _ in range(lives0):
            st = self.settle(lambda s: s['status'] == 'ready')
            before = st['lives']
            p.keyboard.press('Space')  # 真实按键发球
            st, lost = self.wait_until(STATE_JS, lambda s: s['lives'] < before, 90.0)
            if not lost:
                raise RuntimeError('life not lost in real time')
            real.append(self.settle())
        want = [(lives0 - 1 - i, 'ready' if lives0 - 1 - i > 0 else 'lost') for i in range(lives0)]
        got = [(s['lives'], s['status']) for s in real]
        self.chk('F4', '逐次扣命', got == want, 'lives/status=%s' % '/'.join('%d:%s' % g for g in got))
        back = all(self.ball_on_paddle(s) for s in real if s['status'] == 'ready')
        self.chk('F4', '失球后球回挡板', back, '球回挡板=%s' % ('是' if back else '否'))
        self.chk('F4', '顶栏命数', all(s['hudLives'] == s['lives'] for s in real),
                 '顶栏命数=%s' % '/'.join(str(s['hudLives']) for s in real))
        st = real[-1]
        self.chk('F4', '判负', st['status'] == 'lost' and st['lives'] == 0 and st['hudLives'] == 0,
                 'status=%s lives=%d 顶栏命数=%d' % (st['status'], st['lives'], st['hudLives']))
        p.keyboard.press('Space')
        st2 = self.settle()
        self.chk('F4', '判负后空格无效', st2['status'] == 'lost', 'status=%s' % st2['status'])
        lay = self.evaluate(LAYOUT_JS)
        self.chk('V3', '失败提示', '失败' in st['message'] and box_visible(lay['message']), '提示=%s' % st['message'])

        scores = [s['score'] for s in real]
        destroyed = [total0 - s['bricksLeft'] for s in real]
        deltas = [b - a for a, b in zip([0] + scores[:-1], scores)]
        self.chk('Q1', '每块加%d' % per, all(d > 0 and d % per == 0 for d in deltas),
                 '增量=%s' % ','.join(str(d) for d in deltas))
        self.chk('Q1', '得分=已碎×%d' % per, all(sc == per * de for sc, de in zip(scores, destroyed)),
                 'score=%s 已碎=%s' % ('/'.join(str(x) for x in scores), '/'.join(str(x) for x in destroyed)))
        self.chk('Q1', '顶栏与快照', all(hud_ok(s) for s in real),
                 '顶栏=%s' % '/'.join('%d,%d,%d' % (s['hudScore'], s['hudLives'], s['hudLevel']) for s in real))

        # 步进重做同样三次落出，核对与实时轮询的结果一致（只比结果值，不比步数）
        self.evaluate(PAUSE_JS)
        p.keyboard.press('r')
        self.settle(lambda s: s['status'] == 'ready' and s['lives'] == lives0 and s['score'] == 0
                    and s['bricksLeft'] == total0)
        self.mouse_x(400)
        ctl = []
        for _ in range(lives0):
            self.settle(lambda s: s['status'] == 'ready')
            p.keyboard.press('Space')
            before = self.settle(lambda s: s['status'] == 'playing')['lives']
            for _ in range(2000):
                self.evaluate(STEP_JS, 2)
                if self.evaluate(GAME_STATE_JS)['lives'] < before:
                    break
            else:
                raise RuntimeError('life not lost by stepping')
            st = self.settle()
            ctl.append((st['score'], st['bricksLeft'], st['lives'], st['status']))
        real_vals = [(s['score'], s['bricksLeft'], s['lives'], s['status']) for s in real]

        def fmt(seq):
            return '/'.join('%d,%d,%d,%s' % v for v in seq)

        self.chk('F4', '实时与步进一致', ctl == real_vals, '实时=%s 步进=%s' % (fmt(real_vals), fmt(ctl)))
        self.f4_restart('失败后按R', 0)

    def f4_restart(self, label, idx):
        p, f = self.page, self.f
        lv = f['levels'][idx]
        start_score = f['score_per_brick'] * sum(x['bricks'] for x in f['levels'][:idx])
        p.keyboard.press('r')
        st, ok = self.wait_until(
            STATE_JS,
            lambda s: s['status'] == 'ready' and s['lives'] == f['lives'] and s['bricksLeft'] == lv['bricks']
            and s['score'] == start_score and s['levelIndex'] == idx and hud_ok(s), 15.0)
        self.chk('F4', label, ok and self.ball_on_paddle(st),
                 'status=%s lives=%d bricksLeft=%d score=%d 球回挡板=%s' % (
                     st['status'], st['lives'], st['bricksLeft'], st['score'],
                     '是' if self.ball_on_paddle(st) else '否'))

    # --- F3 关卡递进 + Q2 三关递进 ---
    def levels(self):
        f = self.f
        per = f['score_per_brick']
        speeds, rows = [], []
        for idx, lv in enumerate(f['levels']):
            st = self.settle()
            start_score = per * sum(x['bricks'] for x in f['levels'][:idx])
            if idx > 0:
                ok = (st['levelIndex'] == idx and st['level']['cols'] == f['cols'] and st['level']['rows'] == lv['rows']
                      and st['bricksLeft'] == lv['bricks'] and st['status'] == 'ready' and st['score'] == start_score
                      and st['level']['layout'] == f['layouts'][idx] and hud_ok(st))
                self.chk('F3', '第%d关开局' % (idx + 1), ok,
                         'levelIndex=%d cols=%d rows=%d bricksLeft=%d status=%s score=%d 阵型与需求原文一致=%s' % (
                             st['levelIndex'], st['level']['cols'], st['level']['rows'], st['bricksLeft'],
                             st['status'], st['score'], '是' if st['level']['layout'] == f['layouts'][idx] else '否'))
            st = self.launch()
            b = st['ball']
            speeds.append(math.hypot(b['vx'], b['vy']))
            rows.append(st['level']['rows'])
            if idx == 1:
                self.break_n(2)
                self.f4_restart('第二关中途按R', 1)
                self.q3(1, '第二关')
            self.clear_level()
            st = self.settle()
            if idx < len(f['levels']) - 1:
                nxt = f['levels'][idx + 1]
                want_score = per * sum(x['bricks'] for x in f['levels'][:idx + 1])
                ok = (st['levelIndex'] == idx + 1 and st['status'] == 'ready' and st['bricksLeft'] == nxt['bricks']
                      and st['level']['rows'] == nxt['rows'] and st['score'] == want_score and hud_ok(st)
                      and self.ball_on_paddle(st))
                self.chk('F3', '清空第%d关' % (idx + 1), ok,
                         'levelIndex=%d rows=%d bricksLeft=%d status=%s score=%d 球回挡板=%s' % (
                             st['levelIndex'], st['level']['rows'], st['bricksLeft'], st['status'], st['score'],
                             '是' if self.ball_on_paddle(st) else '否'))
            else:
                total = per * sum(x['bricks'] for x in f['levels'])
                ok = (st['status'] == 'won' and st['levelIndex'] == idx and st['bricksLeft'] == 0
                      and st['score'] == total and hud_ok(st))
                self.chk('F3', '清空第%d关' % (idx + 1), ok,
                         'status=%s levelIndex=%d bricksLeft=%d score=%d' % (
                             st['status'], st['levelIndex'], st['bricksLeft'], st['score']))
                lay = self.evaluate(LAYOUT_JS)
                self.chk('V3', '通关提示', '通关' in st['message'] and box_visible(lay['message']),
                         '提示=%s' % st['message'])
                self.page.keyboard.press('Space')
                st2 = self.settle()
                on_paddle = self.ball_on_paddle(st2)
                self.chk('F2', '通关后再按空格无效',
                         st2['status'] == 'won' and on_paddle and st2['score'] == st['score'],
                         'status=%s score=%d 球在挡板=%s' % (st2['status'], st2['score'], '是' if on_paddle else '否'))
                self.f4_restart('通关后按R', idx)
        exp = [lv['speed'] for lv in f['levels']]
        self.chk('Q2', '三关球速', all(abs(s - e) <= 1e-3 for s, e in zip(speeds, exp)),
                 '球速=%s' % '/'.join('%.3f' % s for s in speeds))
        if len(speeds) == 3:
            r1, r2 = speeds[1] / speeds[0], speeds[2] / speeds[1]
            self.chk('Q2', '相邻比1.1', abs(r1 - 1.1) <= 1e-3 and abs(r2 - 1.1) <= 1e-3,
                     '比值=%.6f/%.6f' % (r1, r2))
        else:
            self.chk('Q2', '相邻比1.1', False, '球速样本不足')
        want_rows = [lv['rows'] for lv in f['levels']]
        step_ok = all(rows[i] == rows[i - 1] + 1 for i in range(1, len(rows)))
        self.chk('Q2', '逐关多一行', rows == want_rows and step_ok, '行数=%s' % '/'.join(str(x) for x in rows))

    # --- E1 控制台 / E2 外部请求 ---
    def e1(self):
        self.chk('E1', '控制台无error', len(self.console_errors) == 0, 'error=%d' % len(self.console_errors))

    def e2(self):
        external = 0
        total = 0
        ref_posix = REF.as_posix().lower()
        for url in self.requests:
            low = url.lower()
            if low.startswith('data:') or low.startswith('blob:') or low.startswith('about:'):
                continue
            total += 1
            if self.mode == 'file' and low.startswith('file:'):
                path = unquote(urlsplit(url).path).lstrip('/').lower()
                if path.startswith(ref_posix + '/'):
                    continue
            if self.mode == 'http' and low.startswith(self.origin.lower() + '/'):
                continue
            external += 1
        self.chk('E2', '无外部请求', external == 0 and total > 0, '请求=%d 外部=%d' % (total, external))

    def run(self):
        steps = [
            ('V1', self.v1), ('V2', self.v2), ('V3', self.v3_ready), ('E3', self.e3), ('F3', self.initial),
            ('F1', self.f1), ('F2', self.f2), ('Q3', self.q3, 0, '第一关'),
            ('F4', self.f4_restart_l1), ('F4', self.f4_lives), ('F3', self.levels),
            ('E1', self.e1), ('E2', self.e2),
        ]
        for step in steps:
            cid, fn = step[0], step[1]
            args = step[2:]
            try:
                fn(*args)
            except Exception as exc:  # noqa: BLE001
                self.chk(cid, '异常', False, '异常类型=%s' % type(exc).__name__)
        if self.context is not None:
            try:
                self.context.close()
            except Exception:  # noqa: BLE001
                pass

    def results(self):
        out = []
        for cid in RUNTIME_IDS:
            subs = self.subs.get(cid)
            if not subs:
                out.append((cid, False, '未执行'))
                continue
            ok = all(s[1] for s in subs)
            parts = []
            for label, sub_ok, measured in subs:
                text = '%s：%s' % (label, measured) if measured != '' else label
                parts.append(text if sub_ok else '!!' + text)
            out.append((cid, ok, '；'.join(parts)))
        return out


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002
        pass


def fmt_line(ok, cid, name, detail):
    return '[%s] %s %s | %s' % ('PASS' if ok else 'FAIL', cid, name, detail)


def main():
    lines = []
    facts, fact_errors = parse_facts()
    try:
        structural, title = structural_checks(facts, fact_errors)
    except Exception as exc:  # noqa: BLE001
        structural = [(sid, False, '异常类型=%s' % type(exc).__name__) for sid in S_NAMES]
        title = ''
    lines.append('== 结构断言 ==')
    for sid, ok, detail in structural:
        lines.append(fmt_line(ok, sid, S_NAMES[sid], detail))

    runs = []
    if fact_errors:
        for mode in ('file', 'http'):
            runs.append((mode, [(cid, False, '需求原文数值总表不可解析，未执行') for cid in RUNTIME_IDS]))
    elif sync_playwright is None:
        for mode in ('file', 'http'):
            runs.append((mode, [(cid, False, 'Playwright 不可用（%s），未执行' % PLAYWRIGHT_IMPORT_ERROR)
                                for cid in RUNTIME_IDS]))
    else:
        server = None
        try:
            with sync_playwright() as pw:
                try:
                    browser = pw.chromium.launch(headless=True)
                except Exception as exc:  # noqa: BLE001
                    for mode in ('file', 'http'):
                        runs.append((mode, [(cid, False, '浏览器未能启动（%s），未执行' % type(exc).__name__)
                                            for cid in RUNTIME_IDS]))
                    browser = None
                if browser is not None:
                    try:
                        try:
                            handler = partial(QuietHandler, directory=str(REF))
                            server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
                            threading.Thread(target=server.serve_forever, daemon=True).start()
                            port = server.server_address[1]
                        except Exception as exc:  # noqa: BLE001
                            port = None
                            runs.append(('http', [(cid, False, '本地服务未能启动（%s），未执行' % type(exc).__name__)
                                                  for cid in RUNTIME_IDS]))
                        for mode in ('file', 'http'):
                            if mode == 'http' and port is None:
                                continue
                            run = ModeRun(mode, browser, facts, title)
                            url = REF.joinpath('index.html').as_uri() if mode == 'file' \
                                else 'http://127.0.0.1:%d/index.html' % port
                            run.origin = 'http://127.0.0.1:%d' % (port or 0)
                            try:
                                run.open(url)
                            except Exception as exc:  # noqa: BLE001
                                for cid in RUNTIME_IDS:
                                    run.chk(cid, '页面未能打开', False, '异常类型=%s' % type(exc).__name__)
                                if run.context is not None:
                                    try:
                                        run.context.close()
                                    except Exception:  # noqa: BLE001
                                        pass
                            else:
                                run.run()
                            runs.append((mode, run.results()))
                    finally:
                        try:
                            browser.close()
                        except Exception:  # noqa: BLE001
                            pass
        except Exception as exc:  # noqa: BLE001
            if not runs:
                for mode in ('file', 'http'):
                    runs.append((mode, [(cid, False, 'Playwright 未能启动（%s），未执行' % type(exc).__name__)
                                        for cid in RUNTIME_IDS]))
        finally:
            if server is not None:
                try:
                    server.shutdown()
                    server.server_close()
                except Exception:  # noqa: BLE001
                    pass

    mode_label = {'file': 'file://', 'http': 'http://'}
    order = {'file': 0, 'http': 1}
    runs.sort(key=lambda item: order[item[0]])
    for mode, results in runs:
        lines.append('== 运行断言 · %s ==' % mode_label[mode])
        for cid, ok, detail in results:
            lines.append(fmt_line(ok, cid, NAMES[cid], detail))

    crit_pass = 0
    for cid in CRITERIA:
        rows = [res for _, results in runs for res in results if res[0] == cid]
        if rows and all(r[1] for r in rows):
            crit_pass += 1
    s_total = len(structural)
    s_pass = sum(1 for _, ok, _ in structural if ok)
    r_total = sum(len(results) for _, results in runs)
    r_pass = sum(1 for _, results in runs for _, ok, _ in results if ok)
    per_mode = '，'.join('%s %d/%d' % (mode_label[m], sum(1 for _, ok, _ in res if ok), len(res))
                        for m, res in runs)
    lines.append('== 汇总 ==')
    lines.append('判据 %d/%d PASS（%s）；结构断言 %d/%d PASS；运行断言 %d/%d PASS（%s）' % (
        crit_pass, len(CRITERIA), ' '.join(CRITERIA), s_pass, s_total, r_pass, r_total, per_mode))
    all_ok = crit_pass == len(CRITERIA) and s_pass == s_total and r_pass == r_total
    lines.append('RESULT: %s' % ('ALL PASS' if all_ok else 'FAIL'))
    sys.stdout.write('\n'.join(lines) + '\n')
    sys.stdout.flush()
    return 0 if all_ok else 1


if __name__ == '__main__':
    sys.exit(main())
