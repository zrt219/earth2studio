// SPDX-License-Identifier: Apache-2.0
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRAMES_DIR = path.resolve(__dirname, '../artifacts/latvia_walkthrough_frames');
const URL = process.env.WALKTHROUGH_URL || 'http://localhost:5173/';
const VIEWPORT = { width: 1920, height: 1080 };

async function loadPlaywright() {
  try {
    return await import('playwright');
  } catch {
    const globalPath = pathToFileURL('C:/Users/Zhane/node_modules/playwright/index.mjs').href;
    return await import(globalPath);
  }
}

async function main() {
  fs.mkdirSync(FRAMES_DIR, { recursive: true });
  for (const f of fs.readdirSync(FRAMES_DIR)) {
    if (f.endsWith('.png') || f.endsWith('.jpg')) fs.unlinkSync(path.join(FRAMES_DIR, f));
  }

  const { chromium } = await loadPlaywright();
  const consoleErrors = [];
  const pageErrors = [];

  const browser = await chromium.launch({
    headless: false,
    args: [
      '--use-gl=angle',
      '--use-angle=d3d11',
      '--enable-webgl',
      '--ignore-gpu-blocklist',
      '--enable-gpu-rasterization',
      '--disable-dev-shm-usage',
      '--no-sandbox',
      '--window-size=1920,1080',
    ],
  });

  const context = await browser.newContext({
    viewport: VIEWPORT,
    deviceScaleFactor: 1,
  });

  const page = await context.newPage();
  const cdp = await context.newCDPSession(page);
  page.on('console', msg => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });
  page.on('pageerror', err => pageErrors.push(String(err)));

  await page.goto(URL, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForSelector('#btn-toolbar-latvia', { timeout: 30000 });

  // Inject capture-only cursor dot + EO-Obscura dark/gold lower-third subtitle pill bar
  await page.addStyleTag({
    content: `
      #__rec-cursor {
        position: fixed; left: 960px; top: 540px; width: 14px; height: 14px;
        border-radius: 50%; background: rgba(228,189,106,0.95);
        border: 2px solid #070b18; box-shadow: 0 0 14px rgba(228,189,106,0.85);
        pointer-events: none; z-index: 999999; transform: translate(-50%, -50%);
      }
      #__rec-subtitle {
        position: fixed; left: 50%; bottom: 38px; transform: translateX(-50%);
        max-width: 1180px; width: max-content;
        display: flex; align-items: center; gap: 16px;
        padding: 12px 24px 12px 14px;
        border-radius: 999px;
        background: rgba(7, 11, 24, 0.86);
        backdrop-filter: blur(12px);
        border: 1px solid rgba(228, 189, 106, 0.35);
        box-shadow: 0 12px 36px rgba(0, 0, 0, 0.55);
        z-index: 999998; pointer-events: none;
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
        transition: opacity 0.18s ease;
      }
      #__rec-subtitle-badge {
        flex-shrink: 0;
        padding: 5px 12px;
        border-radius: 999px;
        background: rgba(228, 189, 106, 0.16);
        border: 1px solid rgba(228, 189, 106, 0.55);
        color: #e4bd6a;
        font-size: 13px; font-weight: 700; letter-spacing: 0.08em;
        white-space: nowrap;
      }
      #__rec-subtitle-text {
        color: #f8fafc;
        font-size: 18px; font-weight: 500; line-height: 1.3;
        letter-spacing: 0.01em;
      }
    `,
  });

  await page.evaluate(() => {
    const dot = document.createElement('div');
    dot.id = '__rec-cursor';
    document.body.appendChild(dot);
    window.addEventListener('pointermove', e => {
      dot.style.left = `${e.clientX}px`;
      dot.style.top = `${e.clientY}px`;
    }, { passive: true });

    const bar = document.createElement('div');
    bar.id = '__rec-subtitle';
    bar.innerHTML = `<span id="__rec-subtitle-badge">01 · LATVIA FOCUS</span><span id="__rec-subtitle-text"></span>`;
    document.body.appendChild(bar);
  });

  const setSubtitle = async (badge, text) => {
    await page.evaluate(({ b, t }) => {
      document.getElementById('__rec-subtitle-badge').textContent = b;
      document.getElementById('__rec-subtitle-text').textContent = t;
    }, { b: badge, t: text });
  };

  const setHighlight = async (selector, active) => {
    await page.evaluate(({ sel, on }) => {
      const el = document.querySelector(sel);
      if (!el) return;
      if (on) {
        el.dataset.prevOutline = el.style.outline || '';
        el.dataset.prevShadow = el.style.boxShadow || '';
        el.style.outline = '2px solid #e4bd6a';
        el.style.outlineOffset = '4px';
        el.style.boxShadow = '0 0 24px rgba(228, 189, 106, 0.5)';
      } else {
        el.style.outline = el.dataset.prevOutline || '';
        el.style.boxShadow = el.dataset.prevShadow || '';
        el.style.outlineOffset = '';
      }
    }, { sel: selector, on: active });
  };

  let frameIndex = 0;
  const captureFrame = async () => {
    frameIndex += 1;
    const { data } = await cdp.send('Page.captureScreenshot', { format: 'png' });
    const name = `frame_${String(frameIndex).padStart(4, '0')}.png`;
    fs.writeFileSync(path.join(FRAMES_DIR, name), Buffer.from(data, 'base64'));
  };

  const captureSteps = async (count, stepFn) => {
    for (let i = 0; i < count; i++) {
      if (stepFn) await stepFn(i, count);
      await page.evaluate(() => new Promise(r => requestAnimationFrame(r)));
      await captureFrame();
    }
  };

  const smoothScrollStep = async (containerSel, targetSel, p) => {
    await page.evaluate(({ cSel, tSel, prog }) => {
      const c = document.querySelector(cSel);
      const t = document.querySelector(tSel);
      if (!c || !t) return;
      const start = c.dataset.scrollStart !== undefined ? Number(c.dataset.scrollStart) : c.scrollTop;
      const targetTop = c.dataset.scrollEnd !== undefined
        ? Number(c.dataset.scrollEnd)
        : Math.max(0, start + (t.getBoundingClientRect().top - c.getBoundingClientRect().top) - 48);
      if (c.dataset.scrollStart === undefined) {
        c.dataset.scrollStart = String(start);
        c.dataset.scrollEnd = String(targetTop);
      }
      const ease = prog < 0.5 ? 2 * prog * prog : 1 - Math.pow(-2 * prog + 2, 2) / 2;
      c.scrollTop = start + (targetTop - start) * ease;
    }, { cSel: containerSel, tSel: targetSel, prog: p });
  };

  const resetScrollData = async (containerSel) => {
    await page.evaluate(cSel => {
      const c = document.querySelector(cSel);
      if (c) {
        delete c.dataset.scrollStart;
        delete c.dataset.scrollEnd;
      }
    }, containerSel);
  };

  const movePointer = async (x0, y0, x1, y1, p) => {
    const ease = p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2;
    await page.mouse.move(x0 + (x1 - x0) * ease, y0 + (y1 - y0) * ease);
  };

  // Check WebGL renderer (verify hardware GPU, not SwiftShader)
  const gpuInfo = await page.evaluate(() => {
    const canvas = document.querySelector('canvas');
    if (!canvas) return { renderer: 'no-canvas' };
    const gl = canvas.getContext('webgl2') || canvas.getContext('webgl');
    if (!gl) return { renderer: 'no-webgl' };
    const dbg = gl.getExtension('WEBGL_debug_renderer_info');
    return {
      vendor: dbg ? gl.getParameter(dbg.UNMASKED_VENDOR_WEBGL) : gl.getParameter(gl.VENDOR),
      renderer: dbg ? gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
    };
  });
  console.log('[gpu]', JSON.stringify(gpuInfo));

  // Beat 1: 01 · LATVIA FOCUS — Globe boot & fly-in to Latvia
  console.log('[beat 1] 01 · LATVIA FOCUS');
  await setSubtitle('01 · LATVIA FOCUS', "Focusing on Latvia's Daugava basin in the EO-Obscura Earth-2 Mission Twin.");
  await captureSteps(18);
  const btnBox = await page.locator('#btn-toolbar-latvia').boundingBox();
  if (btnBox) {
    await captureSteps(12, (i, n) => movePointer(960, 540, btnBox.x + btnBox.width / 2, btnBox.y + btnBox.height / 2, i / (n - 1)));
  }
  await page.locator('#btn-toolbar-latvia').click();
  await page.waitForFunction(
    () => (document.getElementById('latvia-status')?.textContent || '').includes('96 actual hourly records'),
    { timeout: 20000 }
  );
  await captureSteps(28);

  // Beat 2a: 02 · VERIFIED GAUGES
  console.log('[beat 2a] 02 · VERIFIED GAUGES');
  await setSubtitle('02 · VERIFIED GAUGES', '96 real LVĢMC hourly observations (Jēkabpils & Pļaviņas) verified with 4 SHA-256 checksums.');
  await resetScrollData('#latvia-evidence');
  await captureSteps(14, (i, n) => smoothScrollStep('#latvia-evidence', '#latvia-chart', i / (n - 1)));
  await captureSteps(14);

  // Beat 2b: 02 · CHART TOOLTIP — Jēkabpils sweep, switch to Pļaviņas, sweep again
  console.log('[beat 2b] 02 · CHART TOOLTIP (Jekabpils -> Plavinas)');
  await setSubtitle('02 · CHART TOOLTIP', 'Interactive persistence baseline comparison: hover inspects exact timestamp, cm level, and error.');
  const chartBox = await page.locator('#latvia-chart').boundingBox();
  if (chartBox) {
    const startX = chartBox.x + (40 / 320) * chartBox.width;
    const endX = chartBox.x + (311 / 320) * chartBox.width;
    const cy = chartBox.y + chartBox.height * 0.45;
    await captureSteps(32, (i, n) => movePointer(startX, cy, endX, cy, i / (n - 1)));
  }
  await page.selectOption('#latvia-station', 'HD073904');
  await captureSteps(18);
  if (chartBox) {
    const startX = chartBox.x + (40 / 320) * chartBox.width;
    const endX = chartBox.x + (311 / 320) * chartBox.width;
    const cy = chartBox.y + chartBox.height * 0.45;
    await captureSteps(28, (i, n) => movePointer(endX, cy, startX, cy, i / (n - 1)));
  }

  // Beat 3: Copernicus EMS historical events
  await resetScrollData('#latvia-evidence');
  await captureSteps(12, (i, n) => smoothScrollStep('#latvia-evidence', '#latvia-events', i / (n - 1)));

  const events = [
    {
      idx: 0,
      badge: '03 · EMSR644 (2023)',
      text: 'January 2023 Jēkabpils ice-jam flood — Copernicus EMS reference AOI (not derived flood extent).',
    },
    {
      idx: 1,
      badge: '03 · EMSR268 (2018)',
      text: 'February 2018 Lielupe & Daugava river flooding — official Copernicus EMS record.',
    },
    {
      idx: 2,
      badge: '03 · EMSR742 (2024)',
      text: 'July 2024 summer storm near Riga (87–193 mm reported) — reference AOI.',
    },
  ];
  for (const ev of events) {
    console.log(`[beat 3] ${ev.badge}`);
    await setSubtitle(ev.badge, ev.text);
    const details = page.locator('#latvia-events details').nth(ev.idx);
    await details.evaluate(el => { el.open = true; });
    const focusBtn = details.locator('button', { hasText: 'Focus region' });
    await focusBtn.click();
    await captureSteps(28);
  }

  // Beat 4: 04 · LIAA READINESS
  console.log('[beat 4] 04 · LIAA READINESS');
  await setSubtitle('04 · LIAA READINESS', 'LIAA 5-area preliminary assessment with explicit funding disclosure & one-click JSON evidence bundle.');
  await resetScrollData('#latvia-evidence');
  await captureSteps(14, (i, n) => smoothScrollStep('#latvia-evidence', '#latvia-liaa', i / (n - 1)));
  await setHighlight('#latvia-liaa', true);
  await captureSteps(22);
  await setHighlight('#latvia-liaa', false);

  await resetScrollData('#latvia-evidence');
  await captureSteps(14, (i, n) => smoothScrollStep('#latvia-evidence', '#latvia-download-bundle', i / (n - 1)));
  const dlBox = await page.locator('#latvia-download-bundle').boundingBox();
  if (dlBox) {
    await page.mouse.move(dlBox.x + dlBox.width / 2, dlBox.y + dlBox.height / 2);
  }
  await setHighlight('#latvia-download-bundle', true);
  await captureSteps(22);
  await setHighlight('#latvia-download-bundle', false);

  await context.close();
  await browser.close();

  console.log(JSON.stringify({
    ok: true,
    framesDir: FRAMES_DIR,
    frameCount: frameIndex,
    gpuInfo,
    consoleErrors,
    pageErrors,
  }, null, 2));
}

main().catch(err => {
  console.error(err);
  process.exit(1);
});
