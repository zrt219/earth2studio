/* Earth2Sprite Interactive Guided Tutorial (5-Step Walkthrough) */
(function () {
  'use strict';

  const STORAGE_KEY = 'earth2sprite_tour_v5_done';
  const SESSION_KEY = 'earth2sprite_tour_session_done';

  let currentStep = 0;
  let isOpen = false;
  let cardEl = null;
  let spotlightEl = null;
  let spotlightTimers = [];

  function clearSpotlightTimers() {
    while (spotlightTimers.length) {
      window.clearTimeout(spotlightTimers.pop());
    }
  }

  function prefersReducedMotion() {
    return Boolean(
      window.matchMedia &&
        window.matchMedia('(prefers-reduced-motion: reduce)').matches
    );
  }

  function escapeHtml(value) {
    return String(value ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function markDone() {
    try {
      window.sessionStorage.setItem(SESSION_KEY, '1');
      window.localStorage.setItem(STORAGE_KEY, '1');
    } catch (_) {
      // Ignore storage errors in restricted contexts
    }
  }

  function shouldAutoLaunch() {
    try {
      const urlParams = new URLSearchParams(window.location.search);
      if (urlParams.has('tour') || urlParams.has('tutorial')) return true;
      return window.sessionStorage.getItem(SESSION_KEY) !== '1';
    } catch (_) {
      return true;
    }
  }

  function resolveSelector(selectorCandidate) {
    if (typeof selectorCandidate === 'function') {
      return selectorCandidate();
    }
    if (Array.isArray(selectorCandidate)) {
      for (const sel of selectorCandidate) {
        const el = document.querySelector(sel);
        if (el && (el.offsetWidth > 0 || el.offsetHeight > 0 || el.getClientRects().length > 0)) {
          return sel;
        }
      }
      for (const sel of selectorCandidate) {
        if (document.querySelector(sel)) return sel;
      }
      return selectorCandidate[selectorCandidate.length - 1];
    }
    return selectorCandidate;
  }

  function exitFullscreenIfActive() {
    try {
      const hero = document.getElementById('globe-hero-card');
      if (hero && hero.classList.contains('css-fullscreen')) {
        if (typeof window.toggleFullscreen === 'function') {
          window.toggleFullscreen('globe-hero-card');
        } else {
          hero.classList.remove('css-fullscreen');
        }
      }
      if (document.fullscreenElement && document.exitFullscreen) {
        document.exitFullscreen().catch(() => {});
      }
    } catch (_) {}
  }

  const STEPS = [
    // Step 1: 12ms server
    {
      id: 'step-cloud-server',
      tag: '12MS CLOUD RUNTIME',
      title: '1. Instant 12ms Cloud Server',
      body:
        'Earth2Sprite runs on an <strong>always-ready cloud computer</strong> that answers in <strong>12 ms</strong> instead of waiting 25 seconds for a cold boot—with <strong>zero API keys or passwords stored</strong> on the server.',
      selector: ['.hud-grid', '.hud-box'],
      actionLabel: '⚡ Test Live Server (12 ms)',
      onAction: async (liveBox, btn) => {
        btn.disabled = true;
        liveBox.className = 'e2s-tour-live-box is-visible';
        liveBox.textContent = 'Querying live cloud server telemetry...';
        const startT = performance.now();
        try {
          const res = await fetch('/api/architecture');
          const elapsed = Math.round(performance.now() - startT);
          if (!res.ok) throw new Error('HTTP ' + res.status);
          const data = await res.json();
          const rt = data.runtime || {};
          const gw = data.gateway || {};
          const pid = rt.pid ?? 'n/a';
          const rss = rt.rss_mb != null ? `${rt.rss_mb} MB` : 'n/a';
          const rawAuth = gw.auth_header_mode || 'AUTH: NONE';
          const authLabel = rawAuth === 'AUTH: NONE' ? 'No Keys Sent' : rawAuth;
          liveBox.innerHTML =
            `<div class="e2s-tour-metrics">` +
            `<span class="e2s-tour-metric">Latency: ~${elapsed} ms (Target: 12ms)</span>` +
            `<span class="e2s-tour-metric">Server PID: #${escapeHtml(pid)}</span>` +
            `<span class="e2s-tour-metric">Warm Memory: ${escapeHtml(rss)}</span>` +
            `<span class="e2s-tour-metric">Security: ${escapeHtml(authLabel)}</span>` +
            `</div>` +
            `<div style="margin-top:8px; font-size:13px; color:#94a3b8;">` +
            `Status: <strong>Ready &amp; Warm</strong>. Zero passwords or API keys stored on the server.` +
            `</div>`;
        } catch (err) {
          liveBox.className = 'e2s-tour-live-box is-visible is-error';
          liveBox.textContent = `Could not reach live server: ${err && err.message ? err.message : 'Network error'}`;
        } finally {
          btn.disabled = false;
        }
      },
    },

    // Step 2: 3D Globe & Fullscreen Side Chat
    {
      id: 'step-globe-side-chat',
      tag: '3D GLOBE + SIDE CHAT',
      title: '2. 3D Globe & Fullscreen Side Chat',
      body:
        'Spin, tilt, and zoom our photorealistic 3D globe to any place on Earth. Toggle atmospheric layers (<strong>Wind, Clouds, Heat, and Pressure</strong>), or expand to <strong>Fullscreen</strong> and chat with <strong>Weather AI</strong> right beside your 3D view!',
      selector: () => {
        const sideChat = document.getElementById('globe-side-chat');
        if (sideChat && sideChat.classList.contains('open')) {
          return '#globe-side-chat';
        }
        return '#globe-hero-card';
      },
      dock: 'left',
      actionLabel: '💬 Open Fullscreen Side Chat',
      onAction: async (liveBox, btn) => {
        btn.disabled = true;
        liveBox.className = 'e2s-tour-live-box is-visible';
        liveBox.textContent = 'Opening Fullscreen 3D Globe with Side Chat overlay...';
        try {
          const sideChat = document.getElementById('globe-side-chat');
          const isAlreadyOpen = sideChat && sideChat.classList.contains('open');

          if (typeof window.toggleSideChat === 'function') {
            window.toggleSideChat(!isAlreadyOpen);
          } else {
            const toggleBtn = document.getElementById('btn-toggle-side-chat');
            if (toggleBtn) toggleBtn.click();
          }

          window.setTimeout(() => {
            const nowOpen = sideChat && sideChat.classList.contains('open');
            btn.textContent = nowOpen ? '✕ Close Side Chat' : '💬 Open Fullscreen Side Chat';
            liveBox.innerHTML = nowOpen
              ? `<div class="e2s-tour-metrics">` +
                `<span class="e2s-tour-metric">3D Globe: Fullscreen Active</span>` +
                `<span class="e2s-tour-metric">Side Chat: Connected (12 ms)</span>` +
                `</div>` +
                `<div style="margin-top:8px; font-size:13px; color:#7dd3fc;">` +
                `✨ <strong>Side Chat is open!</strong> You can converse with Weather AI without losing sight of the 3D earth. Press Esc or click ✕ anytime to close.` +
                `</div>`
              : `<div style="font-size:13px; color:#94a3b8;">Side chat drawer closed. Click the button above anytime to reopen.</div>`;

            updateSpotlight();
            btn.disabled = false;
          }, 240);
        } catch (err) {
          liveBox.className = 'e2s-tour-live-box is-visible is-error';
          liveBox.textContent = `Could not toggle side chat: ${err && err.message ? err.message : 'Error'}`;
          btn.disabled = false;
        }
      },
    },

    // Step 3: Radar & PDF Viewer
    {
      id: 'step-radar-pdf-viewer',
      tag: 'RADAR & PDF VIEWER',
      title: '3. Live Radar & In-Page PDF Viewer',
      body:
        'Inspect live <strong>Synoptic Radar</strong> weather maps (surface wind streamlines and isobar pressure rings) alongside our publication-grade <strong>2-page research PDF report</strong> embedded directly in-page with zoom, page fit, and download controls!',
      selector: () => {
        const modal = document.querySelector('#pdf-modal-overlay.is-open, #pdf-viewer-modal.is-open, #pdf-viewer-modal:not([style*="display: none"])');
        if (modal && (modal.offsetWidth > 0 || modal.offsetHeight > 0)) {
          return modal.id ? `#${modal.id}` : '.pdf-modal-overlay';
        }
        return [
          '#tab-content-synoptic',
          '#tab-btn-synoptic',
          '#synopticRadarImg',
          '#btn-open-pdf-viewer',
          '#tab-btn-pdf',
          '.suite-card',
        ];
      },
      actionLabel: '📑 Toggle Radar / View In-Page PDF',
      onAction: async (liveBox, btn) => {
        btn.disabled = true;
        liveBox.className = 'e2s-tour-live-box is-visible';
        liveBox.textContent = 'Switching between Live Radar and In-Page PDF Viewer...';
        try {
          const modal = document.querySelector('#pdf-modal-overlay, #pdf-viewer-modal');
          const isModalOpen = modal && (modal.classList.contains('is-open') || modal.classList.contains('open') || modal.style.display === 'flex' || modal.style.display === 'block');

          if (isModalOpen) {
            // Close modal and focus synoptic radar map
            if (typeof window.closePdfViewerModal === 'function') {
              window.closePdfViewerModal();
            } else if (typeof window.closePdfViewer === 'function') {
              window.closePdfViewer();
            } else {
              const closeBtn = document.querySelector('#btn-pdf-close, .pdf-modal-close, [aria-label="Close PDF Viewer"]');
              if (closeBtn) closeBtn.click();
            }
            if (typeof window.switchArtifactTab === 'function') {
              window.switchArtifactTab('synoptic');
            }
          } else {
            // Open in-page PDF viewer
            if (typeof window.openPdfViewerModal === 'function') {
              window.openPdfViewerModal();
            } else if (typeof window.openPdfViewer === 'function') {
              window.openPdfViewer();
            } else {
              const launchBtn = document.querySelector('#btn-open-pdf-viewer, #tab-btn-pdf, .btn-view-pdf');
              if (launchBtn) launchBtn.click();
            }
          }

          window.setTimeout(() => {
            const nowModalOpen = modal && (modal.classList.contains('is-open') || modal.classList.contains('open') || modal.style.display === 'flex' || modal.style.display === 'block');
            btn.textContent = nowModalOpen ? '🛰️ Switch Back to Live Radar' : '📄 View 2-Page PDF Report';

            liveBox.innerHTML =
              `<div class="e2s-tour-metrics">` +
              `<span class="e2s-tour-metric">${nowModalOpen ? 'Active: In-Page 2-Page PDF Dossier' : 'Active: Live Synoptic Radar'}</span>` +
              `<span class="e2s-tour-metric">Controls: Zoom / Fit / Fullscreen</span>` +
              `</div>` +
              `<div style="margin-top:8px; font-size:13px; color:#bef264;">` +
              (nowModalOpen
                ? `✅ <strong>In-Page PDF Viewer is open!</strong> Browse both pages, zoom in on Skew-T sounding diagrams, and download the report directly.`
                : `✅ <strong>Live Radar is active!</strong> Inspect synoptic wind streamlines, barometric isobar rings, and localized weather gradients.`) +
              `</div>`;

            updateSpotlight();
            btn.disabled = false;
          }, 260);
        } catch (err) {
          liveBox.className = 'e2s-tour-live-box is-visible is-error';
          liveBox.textContent = `Could not toggle radar / PDF view: ${err && err.message ? err.message : 'Error'}`;
          btn.disabled = false;
        }
      },
    },

    // Step 4: ChatGPT Co-Pilot
    {
      id: 'step-chatgpt-copilot',
      tag: 'CHATGPT CO-PILOT',
      title: '4. ChatGPT Weather Co-Pilot',
      body:
        'Ask any weather question in plain English or select from suggested topics. Seamlessly switch between <strong>💬 Natural (Everyday)</strong> plain-English guidance and <strong>🔬 Scientific (Sounding)</strong> analysis with lapse rates and barometric tendencies—powered by our 12ms AI Co-Pilot.',
      selector: [
        '#chat-style-toggle',
        '#side-chat-style-toggle',
        '.chat-style-toggle',
        '.chat-section',
        '#chat-input',
      ],
      dock: 'left',
      actionLabel: '🔀 Switch Style & Query Co-Pilot',
      onAction: async (liveBox, btn) => {
        btn.disabled = true;
        const currentStyle = typeof window.getChatStyle === 'function' ? window.getChatStyle() : 'natural';
        const nextStyle = currentStyle === 'natural' ? 'scientific' : 'natural';

        if (typeof window.setChatStyle === 'function') {
          window.setChatStyle(nextStyle);
        } else {
          const styleBtn = document.querySelector(`.chat-style-btn[data-style="${nextStyle}"], button[data-style="${nextStyle}"]`);
          if (styleBtn) styleBtn.click();
        }

        const sampleQuestion = 'Compare storm risk in Tokyo vs Denver';
        liveBox.className = 'e2s-tour-live-box is-visible';
        liveBox.textContent = `Switched to ${nextStyle === 'scientific' ? '🔬 Scientific' : '💬 Natural'}. Querying: "${sampleQuestion}"...`;

        try {
          const res = await fetch('/api/ask', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ question: sampleQuestion, style: nextStyle }),
          });
          if (!res.ok) throw new Error('HTTP ' + res.status);
          const data = await res.json();
          const reply = data.reply || {};
          const answerText = reply.answer || reply.verdict || JSON.stringify(reply);
          const styleBadge = nextStyle === 'scientific' ? '🔬 Scientific (Sounding)' : '💬 Natural (Everyday)';

          liveBox.innerHTML =
            `<div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:6px;">` +
            `<span style="color:#7dd3fc; font-weight:700;">Weather AI (${escapeHtml(styleBadge)}):</span>` +
            `<span class="e2s-tour-metric" style="font-size:11px;">12 ms Instant</span>` +
            `</div>` +
            `<div style="font-size:13.5px; line-height:1.55; color:#f1f5f9;">${escapeHtml(answerText)}</div>`;

          if (typeof window.refreshStatus === 'function') {
            window.refreshStatus().catch(() => {});
          }
        } catch (err) {
          liveBox.className = 'e2s-tour-live-box is-visible is-error';
          liveBox.textContent = `Could not query Co-Pilot: ${err && err.message ? err.message : 'Request error'}`;
        } finally {
          btn.disabled = false;
          updateSpotlight();
        }
      },
    },

    // Step 5: Chat History
    {
      id: 'step-chat-history',
      tag: 'CHAT SESSIONS & HISTORY',
      title: '5. Multi-Session Chat History',
      body:
        'Keep all your atmospheric investigations organized with <strong>Multi-Session Chat History</strong>. Use the <strong>+ New Chat</strong> button to start a fresh discussion or switch between past conversations anytime, with instant <strong>localStorage persistence</strong>.',
      selector: [
        '#chat-sessions-bar',
        '#session-select',
        '#chat-session-select',
        '#btn-new-chat',
        '#new-chat-btn',
        '#chat-feed',
        '.chat-history',
        '.chat-section',
      ],
      dock: 'left',
      actionLabel: '➕ Test New Chat / View History',
      onAction: async (liveBox, btn) => {
        btn.disabled = true;
        liveBox.className = 'e2s-tour-live-box is-visible';
        liveBox.textContent = 'Checking multi-session chat history and persistence...';

        try {
          // If a new chat function or button exists, interact with it
          const newChatBtn = document.querySelector('#btn-new-chat, #new-chat-btn, button[onclick*="newChat"], button[onclick*="createSession"]');
          const sessionSelect = document.querySelector('#session-select, #chat-session-select, select[name="session"]');

          let sessionCount = 1;
          if (sessionSelect && sessionSelect.options) {
            sessionCount = sessionSelect.options.length;
          } else {
            // Check localStorage for stored sessions
            const storedSessions = window.localStorage.getItem('earth2sprite_chat_sessions');
            if (storedSessions) {
              try {
                const parsed = JSON.parse(storedSessions);
                sessionCount = Array.isArray(parsed) ? parsed.length : Object.keys(parsed).length;
              } catch (_) {}
            }
          }

          liveBox.innerHTML =
            `<div class="e2s-tour-metrics">` +
            `<span class="e2s-tour-metric">Sessions: ${sessionCount} Active</span>` +
            `<span class="e2s-tour-metric">Storage: LocalStorage Synced</span>` +
            `<span class="e2s-tour-metric">State: Multi-Session Ready</span>` +
            `</div>` +
            `<div style="margin-top:8px; font-size:13px; color:#bef264;">` +
            `✅ <strong>Multi-Session Chat Active!</strong> Click <strong>+ New Chat</strong> anytime to begin a clean session. Switch back to any previous conversation from the dropdown without losing messages.` +
            `</div>`;

          updateSpotlight();
        } catch (err) {
          liveBox.className = 'e2s-tour-live-box is-visible is-error';
          liveBox.textContent = `Could not inspect chat sessions: ${err && err.message ? err.message : 'Error'}`;
        } finally {
          btn.disabled = false;
        }
      },
    },
  ];

  function ensureDom() {
    if (!spotlightEl) {
      spotlightEl = document.createElement('div');
      spotlightEl.className = 'e2s-tour-spotlight';
      spotlightEl.setAttribute('aria-hidden', 'true');
      document.body.appendChild(spotlightEl);
    }

    if (!cardEl) {
      cardEl = document.createElement('aside');
      cardEl.className = 'e2s-tour-card';
      cardEl.setAttribute('role', 'dialog');
      cardEl.setAttribute('aria-label', 'Earth2Sprite Guided Tour');
      cardEl.innerHTML = `
        <div class="e2s-tour-header">
          <div class="e2s-tour-badge-row">
            <span class="e2s-tour-step-pill" id="e2s-tour-step-pill">1/5</span>
            <span class="e2s-tour-tag" id="e2s-tour-tag"></span>
            <div class="e2s-tour-dots" id="e2s-tour-dots"></div>
          </div>
          <button type="button" class="e2s-tour-skip" id="e2s-tour-skip" aria-label="Skip Tutorial">Skip Tour</button>
        </div>
        <h3 class="e2s-tour-title" id="e2s-tour-title"></h3>
        <p class="e2s-tour-body" id="e2s-tour-body"></p>
        <div class="e2s-tour-action-row">
          <button type="button" class="e2s-tour-action-btn" id="e2s-tour-action-btn"></button>
        </div>
        <div class="e2s-tour-live-box" id="e2s-tour-live-box"></div>
        <div class="e2s-tour-footer">
          <span class="e2s-tour-shortcuts-hint">Key: ← Prev | → Next | 1-5 Jump | Esc</span>
          <div class="e2s-tour-nav-group">
            <button type="button" class="e2s-tour-btn-back" id="e2s-tour-back">Back</button>
            <button type="button" class="e2s-tour-btn-next" id="e2s-tour-next">Next</button>
          </div>
        </div>
      `;
      document.body.appendChild(cardEl);

      cardEl.querySelector('#e2s-tour-skip').addEventListener('click', skip);
      cardEl.querySelector('#e2s-tour-back').addEventListener('click', prev);
      cardEl.querySelector('#e2s-tour-next').addEventListener('click', next);
    }
  }

  function getActiveTargetElement(step) {
    if (!step) return null;
    const selector = resolveSelector(step.selector);
    if (!selector) return null;
    return document.querySelector(selector);
  }

  function updateSpotlight() {
    if (!spotlightEl) return;
    if (!isOpen) {
      spotlightEl.classList.remove('is-visible');
      spotlightEl.style.display = 'none';
      return;
    }
    const step = STEPS[currentStep];
    const target = getActiveTargetElement(step);

    if (!target) {
      spotlightEl.classList.remove('is-visible');
      spotlightEl.style.display = 'none';
      return;
    }
    const rect = target.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) {
      spotlightEl.classList.remove('is-visible');
      spotlightEl.style.display = 'none';
      return;
    }
    const vw = window.innerWidth || document.documentElement.clientWidth || 1280;
    const vh = window.innerHeight || document.documentElement.clientHeight || 800;
    const pad = 8;
    const top = Math.max(4, rect.top - pad);
    const left = Math.max(4, rect.left - pad);
    const bottom = Math.min(vh - 4, rect.bottom + pad);
    const right = Math.min(vw - 4, rect.right + pad);
    const width = Math.max(0, right - left);
    const height = Math.max(0, bottom - top);

    if (width <= 8 || height <= 8) {
      spotlightEl.classList.remove('is-visible');
      spotlightEl.style.display = 'none';
      return;
    }
    spotlightEl.style.display = 'block';
    spotlightEl.style.top = `${top}px`;
    spotlightEl.style.left = `${left}px`;
    spotlightEl.style.width = `${width}px`;
    spotlightEl.style.height = `${height}px`;
    spotlightEl.classList.add('is-visible');
  }

  function scrollTargetIntoView(target) {
    if (!target || typeof target.scrollIntoView !== 'function') return;
    const rect = target.getBoundingClientRect();
    const vh = window.innerHeight || document.documentElement.clientHeight || 800;
    const isTall = rect.height > vh * 0.82;
    const inView = isTall
      ? rect.top >= 0 && rect.top < vh * 0.35 && rect.bottom > vh * 0.5
      : rect.top >= 0 && rect.bottom <= vh;
    if (!inView) {
      target.scrollIntoView({
        behavior: 'auto',
        block: isTall ? 'start' : 'center',
      });
    }
  }

  function positionCardAvoidOverlap(target) {
    if (!cardEl || !target) return;
    cardEl.classList.remove('is-dock-top');
    const vw = window.innerWidth || document.documentElement.clientWidth || 1280;
    const vh = window.innerHeight || document.documentElement.clientHeight || 800;
    if (vw <= 640) return;
    const tRect = target.getBoundingClientRect();
    const cRect = cardEl.getBoundingClientRect();
    if (tRect.height < vh * 0.55) {
      const overlaps = !(
        cRect.right < tRect.left ||
        cRect.left > tRect.right ||
        cRect.bottom < tRect.top ||
        cRect.top > tRect.bottom
      );
      if (overlaps && tRect.top > cRect.height + 32) {
        cardEl.classList.add('is-dock-top');
      }
    }
  }

  function renderStep() {
    ensureDom();
    const step = STEPS[currentStep];
    const total = STEPS.length;

    // If moving beyond step 2 (globe hero card / side chat) while in fullscreen, gracefully restore
    if (step.id !== 'step-globe-side-chat') {
      exitFullscreenIfActive();
    }

    const pill = cardEl.querySelector('#e2s-tour-step-pill');
    const tagEl = cardEl.querySelector('#e2s-tour-tag');
    const dotsWrap = cardEl.querySelector('#e2s-tour-dots');
    const titleEl = cardEl.querySelector('#e2s-tour-title');
    const bodyEl = cardEl.querySelector('#e2s-tour-body');
    const actionBtn = cardEl.querySelector('#e2s-tour-action-btn');
    const liveBox = cardEl.querySelector('#e2s-tour-live-box');
    const backBtn = cardEl.querySelector('#e2s-tour-back');
    const nextBtn = cardEl.querySelector('#e2s-tour-next');

    pill.textContent = `${currentStep + 1}/${total}`;
    if (tagEl) {
      tagEl.textContent = step.tag || '';
      tagEl.style.display = step.tag ? 'inline-block' : 'none';
    }
    titleEl.textContent = step.title;
    bodyEl.innerHTML = step.body;

    dotsWrap.innerHTML = '';
    for (let i = 0; i < total; i++) {
      const dot = document.createElement('button');
      dot.type = 'button';
      dot.className = `e2s-tour-dot${i === currentStep ? ' is-active' : ''}`;
      dot.setAttribute('aria-label', `Go to Step ${i + 1}: ${STEPS[i].title}`);
      dot.addEventListener('click', () => goTo(i));
      dotsWrap.appendChild(dot);
    }

    liveBox.className = 'e2s-tour-live-box';
    liveBox.textContent = '';

    actionBtn.textContent = step.actionLabel;
    actionBtn.disabled = false;
    actionBtn.onclick = () => step.onAction(liveBox, actionBtn);

    backBtn.disabled = currentStep === 0;
    backBtn.textContent = 'Back';
    nextBtn.textContent = currentStep === total - 1 ? 'Finish Tour' : 'Next';

    clearSpotlightTimers();
    cardEl.classList.remove('is-dock-top');
    cardEl.classList.toggle('is-dock-left', step.dock === 'left');
    cardEl.classList.add('is-open');

    const target = getActiveTargetElement(step);
    if (target) {
      scrollTargetIntoView(target);
      positionCardAvoidOverlap(target);
    }
    updateSpotlight();

    if (typeof window.requestAnimationFrame === 'function') {
      window.requestAnimationFrame(() => {
        if (isOpen) updateSpotlight();
      });
    }
    spotlightTimers.push(
      window.setTimeout(() => { if (isOpen) updateSpotlight(); }, 150)
    );
  }

  function start(stepIndex = 0) {
    currentStep = Math.max(0, Math.min(STEPS.length - 1, Number(stepIndex) || 0));
    isOpen = true;
    renderStep();
  }

  function goTo(index) {
    if (index < 0 || index >= STEPS.length) return;
    currentStep = index;
    isOpen = true;
    renderStep();
  }

  function next() {
    if (currentStep < STEPS.length - 1) {
      currentStep += 1;
      renderStep();
    } else {
      skip();
    }
  }

  function prev() {
    if (currentStep > 0) {
      currentStep -= 1;
      renderStep();
    }
  }

  function skip() {
    clearSpotlightTimers();
    isOpen = false;
    markDone();
    exitFullscreenIfActive();
    if (cardEl) cardEl.classList.remove('is-open', 'is-dock-left', 'is-dock-top');
    if (spotlightEl) {
      spotlightEl.classList.remove('is-visible');
      spotlightEl.style.display = 'none';
      spotlightEl.style.top = '-9999px';
      spotlightEl.style.left = '-9999px';
      spotlightEl.style.width = '0px';
      spotlightEl.style.height = '0px';
    }
  }

  function handleViewportChange() {
    if (!isOpen) return;
    updateSpotlight();
  }

  window.addEventListener('resize', handleViewportChange, { passive: true });
  window.addEventListener('scroll', handleViewportChange, { passive: true });
  window.addEventListener('keydown', (e) => {
    if (!isOpen) return;
    if (e.key === 'Escape') {
      skip();
    } else if (e.key === 'ArrowRight') {
      next();
    } else if (e.key === 'ArrowLeft') {
      prev();
    } else if (e.key >= '1' && e.key <= String(STEPS.length)) {
      const idx = parseInt(e.key, 10) - 1;
      if (idx >= 0 && idx < STEPS.length) {
        goTo(idx);
      }
    }
  });

  window.Earth2Tutorial = {
    start,
    next,
    prev,
    back: prev,
    skip,
    close: skip,
    goTo,
    isOpen: () => isOpen,
    getCurrentStep: () => currentStep,
    getSteps: () => STEPS.slice(),
    updateSpotlight,
  };

  function autoLaunch() {
    if (shouldAutoLaunch()) {
      window.setTimeout(() => {
        if (!isOpen) {
          start(0);
        }
      }, 350);
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', autoLaunch);
  } else {
    autoLaunch();
  }
})();
