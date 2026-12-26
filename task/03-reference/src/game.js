/*
 * 打砖块 · 参考成品主脚本（零依赖、零外链、零随机）
 *
 * 结构：
 *   1. 常量（与 01-brief/需求原文.md 的数值总表一致）
 *   2. 状态与关卡装载
 *   3. 规则：发球、反弹、得分、命数、过关、重开
 *   4. 渲染与顶栏
 *   5. 输入：方向键 / 鼠标 / 空格 / R
 *   6. 主循环：requestAnimationFrame + 1/60 秒固定步长累加器
 *   7. window.gameState 只读快照；window.brickTest 判定接口（只给判定脚本用，页面玩法不调用）
 */
(function () {
  'use strict';

  // ---------- 1. 常量 ----------
  const W = 800, H = 600;
  const STEP_MS = 1000 / 60;
  const PADDLE_W = 120, PADDLE_H = 14, PADDLE_TOP = 560, PADDLE_SPEED = 8;
  const BALL_R = 7;
  const LAUNCH_DEG = 20;        // 发球方向：竖直向上偏右 20°
  const MAX_BOUNCE_DEG = 60;    // 挡板出球最大偏角
  const MIN_VY_RATIO = 0.35;    // 斜撞砖角反弹后，竖直分量不低于球速的这个比例
  const BRICK_W = 80, BRICK_H = 24, BRICK_GAP = 10, BRICK_TOP = 70;
  const SCORE_PER_BRICK = 10;
  const START_LIVES = 3;
  const COLORS = { bg: '#0b1020', paddle: '#22b8cf', ball: '#ffffff' };
  const ROW_COLORS = ['#ff6b6b', '#ff922b', '#ffd43b', '#51cf66', '#339af0', '#845ef7', '#f06595'];

  const LEVELS = window.BRICK_LEVELS.levels;
  const COLS = window.BRICK_LEVELS.cols;
  const PITCH_X = BRICK_W + BRICK_GAP;
  const PITCH_Y = BRICK_H + BRICK_GAP;
  const BRICK_LEFT = (W - (COLS * BRICK_W + (COLS - 1) * BRICK_GAP)) / 2;

  const canvas = document.getElementById('game');
  const ctx = canvas.getContext('2d');
  const hudScore = document.getElementById('hud-score');
  const hudLives = document.getElementById('hud-lives');
  const hudLevel = document.getElementById('hud-level');
  const messageEl = document.getElementById('message');

  // ---------- 2. 状态与关卡装载 ----------
  const state = {
    status: 'ready',          // ready | playing | lost | won
    score: 0,
    lives: START_LIVES,
    levelIndex: 0,
    levelStartScore: 0,       // 本关开局时的得分，R 键重开时回到这个值
    bricks: [],
    bricksLeft: 0,
    paddle: { x: (W - PADDLE_W) / 2, y: PADDLE_TOP, w: PADDLE_W, h: PADDLE_H },
    ball: { x: 0, y: 0, r: BALL_R, vx: 0, vy: 0 }
  };
  const held = { left: false, right: false };

  function clamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }
  function currentLevel() { return LEVELS[state.levelIndex]; }
  function currentSpeed() { return currentLevel().speed; }

  function buildBricks(index) {
    const layout = LEVELS[index].layout;
    const bricks = [];
    for (let row = 0; row < layout.length; row++) {
      for (let col = 0; col < COLS; col++) {
        if (layout[row].charAt(col) !== '#') continue;
        bricks.push({
          row: row, col: col,
          x: BRICK_LEFT + col * PITCH_X, y: BRICK_TOP + row * PITCH_Y,
          w: BRICK_W, h: BRICK_H, alive: true
        });
      }
    }
    return bricks;
  }

  function attachBall() {
    const p = state.paddle, b = state.ball;
    b.x = p.x + p.w / 2;
    b.y = p.y - b.r;
  }

  function resetBall() {
    state.ball.vx = 0;
    state.ball.vy = 0;
    attachBall();
  }

  function loadLevel(index) {
    state.levelIndex = index;
    state.bricks = buildBricks(index);
    state.bricksLeft = state.bricks.length;
    state.status = 'ready';
    resetBall();
  }

  function readyMessage() {
    return '第 ' + (state.levelIndex + 1) + ' 关 · ' + currentLevel().name.split(' · ')[1] + ' · 按空格发球';
  }

  function setMessage(text) {
    if (messageEl.textContent !== text) messageEl.textContent = text;
  }

  function startGame() {
    state.score = 0;
    state.lives = START_LIVES;
    state.levelStartScore = 0;
    state.paddle.x = (W - PADDLE_W) / 2;
    loadLevel(0);
    setMessage(readyMessage());
    syncHud();
  }

  // ---------- 3. 规则 ----------
  function launchBall() {
    if (state.status !== 'ready') return false;
    const a = LAUNCH_DEG * Math.PI / 180;
    const sp = currentSpeed();
    state.ball.vx = sp * Math.sin(a);
    state.ball.vy = -sp * Math.cos(a);
    state.status = 'playing';
    setMessage('第 ' + (state.levelIndex + 1) + ' 关 · 进行中');
    syncHud();
    return true;
  }

  function restartLevel() {
    state.score = state.levelStartScore;
    state.lives = START_LIVES;
    loadLevel(state.levelIndex);
    setMessage(readyMessage());
    syncHud();
  }

  function loseLife() {
    state.lives -= 1;
    if (state.lives <= 0) {
      state.lives = 0;
      state.status = 'lost';
      state.ball.vx = 0;
      state.ball.vy = 0;
      setMessage('失败：三条命已用尽 · 按 R 重开本关');
    } else {
      state.status = 'ready';
      resetBall();
      setMessage('失一球，还剩 ' + state.lives + ' 条命 · 按空格发球');
    }
  }

  function advanceLevel() {
    const cleared = state.levelIndex + 1;
    if (cleared < LEVELS.length) {
      state.levelStartScore = state.score;
      loadLevel(cleared);
      setMessage('第 ' + cleared + ' 关清空！进入' + readyMessage());
    } else {
      state.status = 'won';
      state.ball.vx = 0;
      state.ball.vy = 0;
      attachBall();
      setMessage('通关：三关全部清空 · 按 R 重打第三关');
    }
  }

  function breakBrick(k) {
    k.alive = false;
    state.bricksLeft -= 1;
    state.score += SCORE_PER_BRICK;
    if (state.bricksLeft === 0) advanceLevel();
  }

  function hitPaddle() {
    const p = state.paddle, b = state.ball;
    if (b.y + b.r < p.y || b.y - b.r > p.y + p.h) return;
    if (b.x + b.r < p.x || b.x - b.r > p.x + p.w) return;
    const cx = clamp(b.x, p.x, p.x + p.w), cy = clamp(b.y, p.y, p.y + p.h);
    const dx = b.x - cx, dy = b.y - cy;
    if (dx * dx + dy * dy > b.r * b.r) return;
    const offset = clamp((b.x - (p.x + p.w / 2)) / (p.w / 2), -1, 1);
    const ang = offset * MAX_BOUNCE_DEG * Math.PI / 180;
    const sp = currentSpeed();
    b.vx = sp * Math.sin(ang);
    b.vy = -sp * Math.cos(ang);
    b.y = p.y - b.r;
  }

  // px, py：这一步移动之前球心的位置，用来判断球是从哪一侧撞上来的
  function hitBricks(px, py) {
    const b = state.ball, r = b.r, EPS = 1e-6;
    for (const k of state.bricks) {
      if (!k.alive) continue;
      if (b.x + r <= k.x || b.x - r >= k.x + k.w || b.y + r <= k.y || b.y - r >= k.y + k.h) continue;
      const cx = clamp(b.x, k.x, k.x + k.w), cy = clamp(b.y, k.y, k.y + k.h);
      const dx = b.x - cx, dy = b.y - cy;
      if (dx * dx + dy * dy > r * r) continue;
      const fromAbove = b.vy > 0 && py + r <= k.y + EPS;
      const fromBelow = b.vy < 0 && py - r >= k.y + k.h - EPS;
      const fromLeft = b.vx > 0 && px + r <= k.x + EPS;
      const fromRight = b.vx < 0 && px - r >= k.x + k.w - EPS;
      if (fromAbove || fromBelow) {
        b.vy = -b.vy;
        b.y = fromAbove ? k.y - r : k.y + k.h + r;
      } else if (fromLeft || fromRight) {
        b.vx = -b.vx;
        b.x = fromLeft ? k.x - r : k.x + k.w + r;
      } else {
        // 斜撞砖角：按「砖角 → 球心」的法线反射，球速不变
        let qx = cx, qy = cy, nx = dx, ny = dy;
        if (nx === 0 && ny === 0) {
          // 球心已经在砖内：用上一步的位置定法线
          qx = clamp(px, k.x, k.x + k.w);
          qy = clamp(py, k.y, k.y + k.h);
          nx = px - qx;
          ny = py - qy;
          if (nx === 0 && ny === 0) continue;
        }
        const len = Math.hypot(nx, ny);
        const ux = nx / len, uy = ny / len;
        const dot = b.vx * ux + b.vy * uy;
        if (dot >= 0) continue; // 正在离开，擦过砖角
        b.vx -= 2 * dot * ux;
        b.vy -= 2 * dot * uy;
        // 竖直分量太小会让球长时间横着飞：不低于球速的 MIN_VY_RATIO 倍
        const sp = currentSpeed();
        if (Math.abs(b.vy) < MIN_VY_RATIO * sp) {
          b.vy = (b.vy > 0 ? 1 : -1) * MIN_VY_RATIO * sp;
          b.vx = (b.vx < 0 ? -1 : 1) * Math.sqrt(sp * sp - b.vy * b.vy);
        }
        b.x = qx + ux * r;
        b.y = qy + uy * r;
      }
      breakBrick(k);
      return;
    }
  }

  // 一个 1/60 秒步长
  function step() {
    if (state.status === 'lost' || state.status === 'won') return;

    const p = state.paddle;
    if (held.left && !held.right) p.x -= PADDLE_SPEED;
    if (held.right && !held.left) p.x += PADDLE_SPEED;
    p.x = clamp(p.x, 0, W - p.w);

    if (state.status === 'ready') {
      attachBall();
      return;
    }

    const b = state.ball, r = b.r;
    const px = b.x, py = b.y;
    b.x += b.vx;
    b.y += b.vy;

    if (b.x < r) { b.x = r; b.vx = Math.abs(b.vx); }
    else if (b.x > W - r) { b.x = W - r; b.vx = -Math.abs(b.vx); }
    if (b.y < r) { b.y = r; b.vy = Math.abs(b.vy); }

    if (b.vy > 0) hitPaddle();
    hitBricks(px, py);

    if (b.y - r > H) loseLife();
  }

  // ---------- 4. 渲染与顶栏 ----------
  function syncHud() {
    const s = String(state.score), l = String(state.lives), v = String(state.levelIndex + 1);
    if (hudScore.textContent !== s) hudScore.textContent = s;
    if (hudLives.textContent !== l) hudLives.textContent = l;
    if (hudLevel.textContent !== v) hudLevel.textContent = v;
  }

  function render() {
    ctx.fillStyle = COLORS.bg;
    ctx.fillRect(0, 0, W, H);

    for (const k of state.bricks) {
      if (!k.alive) continue;
      ctx.fillStyle = ROW_COLORS[k.row % ROW_COLORS.length];
      ctx.fillRect(k.x, k.y, k.w, k.h);
      ctx.fillStyle = 'rgba(255,255,255,0.25)';
      ctx.fillRect(k.x, k.y, k.w, 3);
      ctx.fillStyle = 'rgba(0,0,0,0.22)';
      ctx.fillRect(k.x, k.y + k.h - 3, k.w, 3);
    }

    const p = state.paddle;
    ctx.fillStyle = COLORS.paddle;
    ctx.fillRect(p.x, p.y, p.w, p.h);
    ctx.fillStyle = 'rgba(255,255,255,0.35)';
    ctx.fillRect(p.x, p.y, p.w, 3);

    const b = state.ball;
    if (state.status === 'ready') {
      const a = LAUNCH_DEG * Math.PI / 180;
      ctx.strokeStyle = 'rgba(255,255,255,0.3)';
      ctx.lineWidth = 2;
      ctx.setLineDash([6, 6]);
      ctx.beginPath();
      ctx.moveTo(b.x + Math.sin(a) * (b.r + 4), b.y - Math.cos(a) * (b.r + 4));
      ctx.lineTo(b.x + Math.sin(a) * 72, b.y - Math.cos(a) * 72);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    ctx.fillStyle = COLORS.ball;
    ctx.beginPath();
    ctx.arc(b.x, b.y, b.r, 0, Math.PI * 2);
    ctx.fill();
  }

  // ---------- 5. 输入 ----------
  window.addEventListener('keydown', function (e) {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    switch (e.key) {
      case 'ArrowLeft':
      case 'Left':
        held.left = true;
        e.preventDefault();
        break;
      case 'ArrowRight':
      case 'Right':
        held.right = true;
        e.preventDefault();
        break;
      case ' ':
      case 'Spacebar':
        if (!e.repeat) launchBall();
        e.preventDefault();
        break;
      case 'r':
      case 'R':
        if (!e.repeat) restartLevel();
        break;
      default:
        break;
    }
  });

  window.addEventListener('keyup', function (e) {
    if (e.key === 'ArrowLeft' || e.key === 'Left') held.left = false;
    if (e.key === 'ArrowRight' || e.key === 'Right') held.right = false;
  });

  window.addEventListener('blur', function () {
    held.left = false;
    held.right = false;
  });

  canvas.addEventListener('mousemove', function (e) {
    const rect = canvas.getBoundingClientRect();
    const x = (e.clientX - rect.left) * (canvas.width / rect.width);
    state.paddle.x = clamp(x - state.paddle.w / 2, 0, W - state.paddle.w);
    if (state.status === 'ready') attachBall();
  });

  // ---------- 6. 主循环 ----------
  let autoStep = true;
  let lastTime = 0;
  let acc = 0;

  function frame(now) {
    if (!lastTime) lastTime = now;
    if (autoStep) {
      acc += Math.min(now - lastTime, 100);
      while (acc >= STEP_MS) {
        step();
        acc -= STEP_MS;
      }
    } else {
      acc = 0;
    }
    lastTime = now;
    syncHud();
    render();
    requestAnimationFrame(frame);
  }

  // ---------- 7. 快照与判定接口 ----------
  function snapshot() {
    return Object.freeze({
      score: state.score,
      lives: state.lives,
      levelIndex: state.levelIndex,
      bricksLeft: state.bricksLeft,
      status: state.status
    });
  }

  Object.defineProperty(window, 'gameState', {
    get: snapshot,
    enumerable: true,
    configurable: false
  });

  window.brickTest = Object.freeze({
    pause: function () { autoStep = false; acc = 0; return true; },
    resume: function () { autoStep = true; acc = 0; lastTime = 0; return true; },
    step: function (n) {
      const count = Math.max(0, n | 0);
      for (let i = 0; i < count; i++) step();
      syncHud();
      render();
      return snapshot();
    },
    placeBall: function (x, y, dirX, dirY) {
      if (state.status !== 'playing') return false;
      const b = state.ball;
      const len = Math.hypot(dirX, dirY);
      b.x = x;
      b.y = y;
      if (len > 0) {
        const sp = currentSpeed();
        b.vx = sp * dirX / len;
        b.vy = sp * dirY / len;
      } else {
        b.vx = 0;
        b.vy = 0;
      }
      return true;
    },
    ball: function () {
      const b = state.ball;
      return Object.freeze({ x: b.x, y: b.y, r: b.r, vx: b.vx, vy: b.vy });
    },
    paddle: function () {
      const p = state.paddle;
      return Object.freeze({ x: p.x, y: p.y, w: p.w, h: p.h });
    },
    bricks: function () {
      return state.bricks.map(function (k) {
        return Object.freeze({ row: k.row, col: k.col, x: k.x, y: k.y, w: k.w, h: k.h, alive: k.alive });
      });
    },
    level: function () {
      const lv = currentLevel();
      return Object.freeze({
        index: state.levelIndex,
        name: lv.name,
        cols: COLS,
        rows: lv.layout.length,
        speed: lv.speed,
        layout: lv.layout.slice()
      });
    }
  });

  startGame();
  render();
  requestAnimationFrame(frame);
})();
