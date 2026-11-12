import { escapeHtml } from '../../utils/escape.js';
/**
 * Tumor Intelligence Panel UI Component
 * Patient intensity simulator and breast mass classifier. Every value shown comes from the API.
 */

const API_BASE = '/api/v1/python/tumor-intelligence';
const POLL_MS = 3000;

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function fmt(value, digits = 2) {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—';
}

function pct(value, digits = 1) {
  return typeof value === 'number' ? `${(value * 100).toFixed(digits)}%` : '—';
}

async function requestJson(path, payload) {
  const res = await fetch(`${API_BASE}/${path}`, payload === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const body = await res.json();
  if (!res.ok) throw new Error(body.error || `Request failed (${res.status})`);
  return body;
}

function statTile(label, value) {
  return `<div class="val-section-card" style="flex:1; min-width:130px; padding:0.6rem;">
    <div class="text-muted" style="font-size:0.7rem;">${esc(label)}</div>
    <div style="font-size:1.05rem; font-weight:600;">${esc(value)}</div>
  </div>`;
}

function trajectoryChart(result) {
  const history = result.history;
  const forecast = result.forecast;
  const width = 760, height = 280, left = 52, right = 14, top = 12, bottom = 34;
  const values = [
    ...history.map((h) => h.psa).filter((v) => v != null),
    ...history.map((h) => h.fitted),
    ...forecast.flatMap((f) => [f.low80, f.high80]),
  ].filter((v) => v > 0);
  const logs = values.map(Math.log10);
  const minY = Math.floor(Math.min(...logs)), maxY = Math.ceil(Math.max(...logs));
  const minX = history[0].day, maxX = forecast[forecast.length - 1].day;
  const x = (d) => left + ((d - minX) / Math.max(1, maxX - minX)) * (width - left - right);
  const y = (v) => top + (1 - (Math.log10(Math.max(v, 10 ** minY)) - minY) / Math.max(1, maxY - minY)) * (height - top - bottom);
  const path = (rows, key) => rows.map((r, i) => `${i ? 'L' : 'M'}${x(r.day).toFixed(1)},${y(r[key]).toFixed(1)}`).join(' ');

  const onBands = [];
  history.forEach((h, i) => {
    const next = history[i + 1];
    if (h.onTreatment && next) {
      onBands.push(`<rect x="${escapeHtml(x(h.day).toFixed(1))}" y="${escapeHtml(top)}" width="${escapeHtml((x(next.day) - x(h.day)).toFixed(1))}" height="${escapeHtml(height - top - bottom)}" fill="rgba(56,189,248,0.08)"></rect>`);
    }
  });
  const gridlines = [];
  for (let e = minY; e <= maxY; e += 1) {
    gridlines.push(`<line x1="${escapeHtml(left)}" x2="${escapeHtml(width - right)}" y1="${escapeHtml(y(10 ** e))}" y2="${escapeHtml(y(10 ** e))}" stroke="rgba(148,163,184,0.2)"></line>
      <text x="${escapeHtml(left - 6)}" y="${escapeHtml(y(10 ** e) + 4)}" text-anchor="end" font-size="10" fill="#94a3b8">${escapeHtml(10 ** e)}</text>`);
  }
  const band = `${forecast.map((f, i) => `${i ? 'L' : 'M'}${x(f.day).toFixed(1)},${y(f.high80).toFixed(1)}`).join(' ')} ${[...forecast].reverse().map((f) => `L${x(f.day).toFixed(1)},${y(f.low80).toFixed(1)}`).join(' ')} Z`;
  const dots = history.filter((h) => h.psa != null && h.psa > 0)
    .map((h) => `<circle cx="${escapeHtml(x(h.day).toFixed(1))}" cy="${escapeHtml(y(h.psa).toFixed(1))}" r="2.5" fill="#f8fafc"></circle>`).join('');

  return `<svg viewBox="0 0 ${escapeHtml(width)} ${escapeHtml(height)}" role="img" aria-label="PSA history, fitted curve and forecast" style="width:100%; height:auto;">
    ${onBands.join('')}${gridlines.join('')}
    <path d="${escapeHtml(band)}" fill="rgba(244,114,182,0.2)"></path>
    <path d="${escapeHtml(path(history, 'fitted'))}" fill="none" stroke="#38bdf8" stroke-width="1.5"></path>
    <path d="${escapeHtml(path(forecast, 'psa'))}" fill="none" stroke="#f472b6" stroke-width="2"></path>
    ${dots}
    <text x="${escapeHtml((left + width - right) / 2)}" y="${escapeHtml(height - 8)}" text-anchor="middle" font-size="11" fill="#94a3b8">Days since first record</text>
    <text x="12" y="${escapeHtml((top + height - bottom) / 2)}" text-anchor="middle" font-size="11" fill="#94a3b8" transform="rotate(-90 12 ${escapeHtml((top + height - bottom) / 2)})">PSA, ng/mL (log)</text>
  </svg>
  <div class="text-muted" style="font-size:0.7rem;">Dots: measured PSA. Blue: model fit. Pink: projection with 80% interval. Shaded background: on treatment.</div>`;
}

function renderIntensityResult(el, result) {
  if (result.status !== 'success') {
    el.innerHTML = `<div class="empty-terminal-prompt">${esc(result.reason || result.progress || result.error || result.status)}</div>`;
    return;
  }
  const i = result.intensity;
  const v = result.validation;
  el.innerHTML = `
    <div style="display:flex; gap:0.5rem; flex-wrap:wrap; margin-bottom:0.5rem;">
      ${statTile('Current PSA', fmt(i.currentPsa))}
      ${statTile('Estimated PSA floor', fmt(i.floorPsa))}
      ${statTile('Doubling time', i.doublingTimeDays ? `${escapeHtml(fmt(i.doublingTimeDays, 0))} days` : 'Not rising')}
      ${statTile('Resistance drift', `${escapeHtml(fmt(i.resistanceDriftPerYear))} log-PSA per year`)}
    </div>
    ${trajectoryChart(result)}
    <p class="text-muted" style="font-size:0.75rem;">${esc(i.definition)} ${esc(result.scope)}</p>
    <p class="text-muted" style="font-size:0.75rem;">${esc(result.scenarioNotice)}</p>
    <p class="text-muted" style="font-size:0.75rem;">Held-out validation: median log-PSA error ${escapeHtml(fmt(v.cycle2Forecast.median_log_psa_rmse))} across ${esc(v.cycle2Forecast.n_patients)} patients; nominal 80% interval covered ${escapeHtml(pct(v.intervalCoverage.nominal_80))}; relapse AUROC ${escapeHtml(fmt(v.relapseDiscrimination.intensity_floor_auroc))} vs ${escapeHtml(fmt(v.relapseDiscrimination.cycle1_nadir_auroc))} for Cycle 1 nadir PSA. The index describes current state and is not a validated relapse risk score.</p>`;
}

function renderClassification(el, result, trueLabel) {
  if (result.status !== 'success') {
    el.innerHTML = `<div class="empty-terminal-prompt">${esc(result.reason || result.progress || result.error || result.status)}</div>`;
    return;
  }
  el.innerHTML = `
    <div style="display:flex; gap:0.5rem; flex-wrap:wrap; margin-bottom:0.5rem;">
      ${statTile('Model call', result.call)}
      ${statTile('Malignant probability', result.malignantProbability == null ? 'Not reported' : pct(result.malignantProbability))}
      ${trueLabel ? statTile('Recorded label (held out)', trueLabel) : ''}
    </div>
    ${result.reason ? `<p class="text-muted" style="font-size:0.75rem;">${esc(result.reason)}</p>` : ''}
    <p class="text-muted" style="font-size:0.75rem;">${esc(result.scope)}</p>`;
}

function renderReady(container, status, patients) {
  const malignancy = status.malignancy;
  const test = malignancy.evaluation.locked_test;
  const examples = malignancy.heldOutExamples;
  container.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:1rem; padding:0.5rem;">
      <div>
        <div class="glow-cyan-text" style="font-weight:600; font-size:0.95rem;">Tumor Intelligence</div>
        <div class="text-muted" style="font-size:0.75rem;">${esc(status.notice)}</div>
      </div>
      <div class="val-section-card" style="padding:0.75rem;">
        <h5>Patient intensity simulator</h5>
        <div style="display:flex; gap:0.5rem; flex-wrap:wrap; align-items:center; margin-bottom:0.5rem;">
          <label style="font-size:0.75rem;">Patient
            <select id="ti-patient">${patients.map((p) => `<option value="${esc(p.id)}">${esc(p.cohort)} #${esc(p.patientId)} (${esc(p.nVisits)} PSA values)</option>`).join('')}</select>
          </label>
          <label style="font-size:0.75rem;">Projected schedule
            <select id="ti-schedule">
              <option value="on">Stay on treatment, 1 year</option>
              <option value="off">Stay off treatment, 1 year</option>
              <option value="cycle">6 months off, then 6 months on</option>
            </select>
          </label>
          <button id="ti-run" class="btn-primary-action"><span>Simulate</span></button>
        </div>
        <div id="ti-result"><div class="empty-terminal-prompt">Choose a patient and run the simulation.</div></div>
      </div>
      <div class="val-section-card" style="padding:0.75rem;">
        <h5>Breast mass classifier</h5>
        <p class="text-muted" style="font-size:0.75rem;">${esc(malignancy.scope)} Locked test AUROC ${escapeHtml(fmt(test.auroc, 3))} on ${esc(malignancy.evaluation.n_locked_test)} masses. Calls were made on ${escapeHtml(pct(test.decided_fraction))}; the rest were indeterminate.</p>
        <div style="display:flex; gap:0.5rem; flex-wrap:wrap; align-items:center; margin-bottom:0.5rem;">
          <label style="font-size:0.75rem;">Held-out example
            <select id="ti-example">${examples.map((e, idx) => `<option value="${escapeHtml(idx)}">Example ${escapeHtml(idx + 1)}</option>`).join('')}</select>
          </label>
          <button id="ti-classify" class="btn-secondary-action"><span>Classify</span></button>
        </div>
        <div id="ti-class-result"><div class="empty-terminal-prompt">Run a held-out example.</div></div>
      </div>
    </div>`;

  const schedules = {
    on: [{ days: 365, onTreatment: true }],
    off: [{ days: 365, onTreatment: false }],
    cycle: [{ days: 180, onTreatment: false }, { days: 180, onTreatment: true }],
  };
  const resultEl = container.querySelector('#ti-result');
  container.querySelector('#ti-run').addEventListener('click', async () => {
    resultEl.innerHTML = '<div class="empty-terminal-prompt">Simulating...</div>';
    try {
      const body = await requestJson('simulate', {
        cohortPatientId: container.querySelector('#ti-patient').value,
        futureSchedule: schedules[container.querySelector('#ti-schedule').value],
      });
      renderIntensityResult(resultEl, body);
    } catch (err) {
      resultEl.innerHTML = `<div class="empty-terminal-prompt">${esc(err.message)}</div>`;
    }
  });
  const classEl = container.querySelector('#ti-class-result');
  container.querySelector('#ti-classify').addEventListener('click', async () => {
    const example = examples[Number(container.querySelector('#ti-example').value)];
    try {
      renderClassification(classEl, await requestJson('classify', { features: example.features }), example.true_label);
    } catch (err) {
      classEl.innerHTML = `<div class="empty-terminal-prompt">${esc(err.message)}</div>`;
    }
  });
}

export function renderTumorIntelligence(container) {
  async function load() {
    if (!container.isConnected) return;
    try {
      const status = await requestJson('status');
      if (status.status === 'training') {
        container.innerHTML = `<div class="empty-terminal-prompt">Fetching data and training models. This can take several minutes. ${esc(status.progress)}</div>`;
        setTimeout(load, POLL_MS);
        return;
      }
      if (status.status !== 'ready') {
        container.innerHTML = `<div class="empty-terminal-prompt">Training failed: ${esc(status.error)}</div>`;
        return;
      }
      const list = await requestJson('patients');
      renderReady(container, status, list.patients);
    } catch (err) {
      container.innerHTML = `<div class="empty-terminal-prompt">${esc(err.message)}</div>`;
    }
  }
  container.innerHTML = '<div class="empty-terminal-prompt">Loading Tumor Intelligence...</div>';
  load();
}
