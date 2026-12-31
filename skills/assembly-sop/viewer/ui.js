import { StepPlayer } from './step-player.js';

// Generic data-driven UI controller wired exclusively to StepPlayer + sop.json.
// Zero product-specific strings, part names, or coordinates live here.
const viewport = document.getElementById('viewport');
const loaderOverlay = document.getElementById('loader');
const loaderTitle = document.getElementById('loader-title');
const loaderStatus = document.getElementById('loader-status');
const loaderBar = document.getElementById('loader-bar');
const loaderCount = document.getElementById('loader-count');
const loaderPct = document.getElementById('loader-pct');

const brandTitle = document.getElementById('brand-title');
const brandSub = document.getElementById('brand-sub');
const sidebarTitle = document.getElementById('sidebar-title');
const stepListEl = document.getElementById('step-list');
const ticksEl = document.getElementById('timeline-ticks');
const timelineSlider = document.getElementById('timeline-slider');
const timeLabel = document.getElementById('time-label');
const timeTotal = document.getElementById('time-total');
const explodeSlider = document.getElementById('explode-slider');
const explodeVal = document.getElementById('explode-val');

const btnPlay = document.getElementById('btn-play');
const btnPrev = document.getElementById('btn-prev');
const btnNext = document.getElementById('btn-next');
const btnRestart = document.getElementById('btn-restart');
const btnLoop = document.getElementById('btn-loop');
const btnFollow = document.getElementById('btn-follow');
const btnGhost = document.getElementById('btn-ghost');
const btnExplode = document.getElementById('btn-explode');
const btnGuides = document.getElementById('btn-guides');
const btnResetCam = document.getElementById('btn-reset-cam');
const sidebarEl = document.getElementById('sidebar');
const btnToggleSidebar = document.getElementById('btn-toggle-sidebar');
const btnOpenSidebar = document.getElementById('btn-open-sidebar');
const hoverTip = document.getElementById('hover-tip');

const activeStepNum = document.getElementById('active-step-num');
const activeStepBadge = document.getElementById('active-step-badge');
const activeStepCat = document.getElementById('active-step-cat');
const activeStepTitle = document.getElementById('active-step-title');
const activeStepDesc = document.getElementById('active-step-desc');
const activeStepTip = document.getElementById('active-step-tip');

const params = new URLSearchParams(window.location.search);
const sopUrl = params.get('sop') || './sop/sop.json';

let stepButtons = [];
let actTagMap = new Map();
let totalSteps = 0;

function updatePlayButton(playing) {
  btnPlay.textContent = playing ? '⏸ Pause' : '▶ Play';
}

function buildSidebar(doc, totalDuration, windows) {
  document.title = `${doc.product.name} — Interactive 3D Assembly SOP`;
  brandTitle.textContent = doc.product.name;
  brandSub.textContent = doc.product.subtitle;
  loaderTitle.textContent = doc.product.name;
  timeTotal.textContent = `${totalDuration.toFixed(1)}s`;

  const nonOrbitSteps = doc.steps.filter((s) => !s.orbit).length;
  totalSteps = nonOrbitSteps;
  sidebarTitle.textContent = `${nonOrbitSteps} Steps${doc.steps.length > nonOrbitSteps ? ' + Showcase' : ''}`;

  const actMap = new Map((doc.acts || []).map((a) => [a.id, a]));
  actTagMap = new Map((doc.acts || []).map((a) => [a.id, a.tag]));

  stepListEl.innerHTML = '';
  ticksEl.innerHTML = '';
  stepButtons = [];

  let lastAct = null;
  windows.forEach((w, idx) => {
    const st = w.spec;
    if (st.act !== lastAct && actMap.has(st.act)) {
      const div = document.createElement('div');
      div.className = 'act-divider';
      div.textContent = actMap.get(st.act).label;
      stepListEl.appendChild(div);
      lastAct = st.act;
    }

    const btn = document.createElement('button');
    btn.className = 'step-item';
    btn.innerHTML = `
      <span class="step-num">${st.orbit ? '★' : String(st.step).padStart(2, '0')}</span>
      <div class="step-item-text">
        <div class="step-item-name">${st.shortTitle}</div>
        <div class="step-item-badge">${st.badge}</div>
      </div>
    `;
    btn.addEventListener('click', () => player.jumpToStep(idx, true, 0.02));
    stepListEl.appendChild(btn);
    stepButtons.push(btn);

    if (idx > 0) {
      const tick = document.createElement('div');
      tick.className = 'tick-mark';
      tick.style.left = `${(w.startT / totalDuration) * 100}%`;
      ticksEl.appendChild(tick);
    }
  });
}

function updateStepCard(idx, st) {
  const tag = actTagMap.get(st.act) || '';
  activeStepNum.textContent = st.orbit
    ? tag || 'SHOWCASE'
    : `${tag ? `${tag} · ` : ''}STEP ${String(st.step).padStart(2, '0')} / ${totalSteps}`;
  activeStepBadge.textContent = st.badge;
  activeStepCat.textContent = st.category;
  activeStepTitle.textContent = st.title;
  activeStepDesc.textContent = st.description;
  activeStepTip.textContent = st.tip ? `Tip: ${st.tip}` : '';
  activeStepTip.style.display = st.tip ? 'block' : 'none';

  stepButtons.forEach((btn, i) => {
    btn.classList.toggle('active', i === idx);
    btn.classList.toggle('done', i < idx);
  });
  stepButtons[idx]?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

const player = new StepPlayer(viewport, {
  onProgress(loaded, total, label) {
    const pct = Math.round((loaded / Math.max(1, total)) * 100);
    loaderBar.style.width = `${pct}%`;
    loaderCount.textContent = `${loaded} / ${total} parts`;
    loaderPct.textContent = `${pct}%`;
    loaderStatus.textContent = `Loaded ${label}`;
  },
  onReady(doc, totalDuration, windows) {
    buildSidebar(doc, totalDuration, windows);
    updateStepCard(0, windows[0].spec);
  },
  onStepChange(idx, st) {
    updateStepCard(idx, st);
  },
  onTimeUpdate(time, totalDuration) {
    if (totalDuration > 0) {
      timelineSlider.value = String(Math.round((time / totalDuration) * 1000));
    }
    timeLabel.textContent = `${time.toFixed(1)}s`;
  },
  onPlayStateChange(playing) {
    updatePlayButton(playing);
  },
  onExplodeChange(val01) {
    const pct = Math.round(val01 * 100);
    explodeSlider.value = String(pct);
    explodeVal.textContent = `${pct}%`;
    btnExplode.classList.toggle('active', val01 > 0.01);
  },
  onGhostChange(enabled) {
    btnGhost.classList.toggle('active', enabled);
  },
  onHover(info) {
    if (info) {
      hoverTip.textContent = info.title;
      hoverTip.style.left = `${info.clientX + 14}px`;
      hoverTip.style.top = `${info.clientY - 12}px`;
      hoverTip.classList.remove('hidden');
    } else {
      hoverTip.classList.add('hidden');
    }
  },
});

// Transport & toolbar bindings
btnPlay.addEventListener('click', () => player.togglePlay());
btnPrev.addEventListener('click', () => player.prevStep());
btnNext.addEventListener('click', () => player.nextStep());
btnRestart.addEventListener('click', () => player.restart());

let loopEnabled = true;
btnLoop.addEventListener('click', () => {
  loopEnabled = !loopEnabled;
  btnLoop.classList.toggle('active', loopEnabled);
  player.setLoop(loopEnabled);
});

let followEnabled = true;
btnFollow.addEventListener('click', () => {
  followEnabled = !followEnabled;
  btnFollow.classList.toggle('active', followEnabled);
  player.setCameraFollow(followEnabled);
});

let guidesEnabled = true;
btnGuides.addEventListener('click', () => {
  guidesEnabled = !guidesEnabled;
  btnGuides.classList.toggle('active', guidesEnabled);
  player.setGuides(guidesEnabled);
});

btnGhost.addEventListener('click', () => player.setGhost(!player.isGhostEnabled()));
btnExplode.addEventListener('click', () => player.setExplode(player.getExplode() > 0.5 ? 0 : 1, true));
btnResetCam.addEventListener('click', () => player.resetCamera());

btnToggleSidebar.addEventListener('click', () => {
  sidebarEl.classList.add('collapsed');
  btnOpenSidebar.classList.remove('hidden');
});
btnOpenSidebar.addEventListener('click', () => {
  sidebarEl.classList.remove('collapsed');
  btnOpenSidebar.classList.add('hidden');
});

timelineSlider.addEventListener('input', () => {
  player.pause();
  const t = (Number(timelineSlider.value) / 1000) * player.getTotalDuration();
  player.seek(t, false);
});

explodeSlider.addEventListener('input', () => {
  player.setExplode(Number(explodeSlider.value) / 100, false);
});

document.querySelectorAll('.speed-btn').forEach((btn) => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.speed-btn').forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    player.setSpeed(Number(btn.dataset.speed));
  });
});

window.addEventListener('keydown', (e) => {
  if (e.target.tagName === 'INPUT') return;
  if (e.code === 'Space') {
    e.preventDefault();
    player.togglePlay();
  } else if (e.code === 'ArrowRight') {
    player.nextStep();
  } else if (e.code === 'ArrowLeft') {
    player.prevStep();
  } else if (e.key === 'r' || e.key === 'R') {
    player.restart();
  } else if (e.key === 'e' || e.key === 'E') {
    btnExplode.click();
  } else if (e.key === 'g' || e.key === 'G') {
    btnGhost.click();
  } else if (e.key === 'f' || e.key === 'F') {
    btnFollow.click();
  }
});

// Boot & support query params (?sop=, ?step=, ?explode=, ?ghost=, ?paused=, ?snapshot=, ?debug=, ?dumpImg=)
player
  .load(sopUrl)
  .then((doc) => {
    const qStep = params.has('step') ? Number(params.get('step')) : null;
    const qExplode = params.has('explode') ? Number(params.get('explode')) : 0;
    const qGhost = params.get('ghost') === '1';
    const qPaused = params.get('paused') === '1';
    const qSnapshot = params.get('snapshot') === '1';

    if (qGhost) player.setGhost(true);
    if (qStep !== null && !Number.isNaN(qStep)) {
      const idx = Math.max(0, Math.min(doc.steps.length - 1, qStep - 1));
      const st = doc.steps[idx];
      const frac = st.orbit ? 0.1 : params.get('end') === '1' ? 0.98 : 0.45;
      player.jumpToStep(idx, true, frac);
      if (st.camera) player.snapCamera(st.camera);
    }
    if (qExplode > 0) {
      player.setExplode(qExplode, false);
      if (doc.scene.explodeCamera) player.snapCamera(doc.scene.explodeCamera);
    }

    if (qSnapshot) {
      loaderOverlay.style.transition = 'none';
      loaderOverlay.classList.add('done');
      player.renderSnapshot();
      if (params.get('debug') === '1') {
        const pre = document.createElement('pre');
        pre.id = 'debug-dump';
        pre.textContent = JSON.stringify(player.getDebugSnapshot(), null, 2);
        document.body.appendChild(pre);
        if (params.get('dumpImg') === '1') {
          const imgPre = document.createElement('pre');
          imgPre.id = 'debug-img';
          imgPre.textContent = player.captureDataUrl();
          document.body.appendChild(imgPre);
        }
      }
      return;
    }

    setTimeout(() => {
      loaderOverlay.classList.add('done');
      if (!qPaused) player.play();
    }, 220);
  })
  .catch((err) => {
    console.error(err);
    loaderStatus.textContent = `Error loading SOP: ${err.message}`;
  });
