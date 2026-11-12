/**
 * PERSEPHONE Clinical Monitoring & Longitudinal Intelligence Console (Tab 12)
 *
 * Implements high-density precision oncology longitudinal cockpit:
 * - Patient Timeline
 * - Tumor-Volume Trajectory
 * - Treatment Cycles
 * - Toxicity Trajectory
 * - Biomarker Evolution
 * - Response Classification
 * - Alert Stream
 */

import { escapeHtml } from '../../utils/escape.js';
import { patientStore } from '../../state/patient.store.js';

const NO_RECORD = '<span class="text-muted" style="font-size:0.72rem;">No timeline on this patient\'s record.</span>';

const monitoringBody = () => {
  const patient = patientStore.getActivePatient();
  return JSON.stringify({ patientId: patient.id, timeline: patient.timeline || [] });
};

const patientEvents = () => patientStore.getActivePatient().timeline || [];

export function renderClinicalMonitoring(container) {
  container.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:1rem; padding:0.5rem;">
      <div style="display:flex; align-items:center; gap:0.5rem;">
        <i data-lucide="line-chart" style="width:18px; height:18px; color:var(--cyan);"></i>
        <span class="glow-cyan-text" style="font-weight:600; font-size:0.95rem;">Clinical Monitoring & Longitudinal Intelligence</span>
        <span class="text-muted" style="margin-left:auto; font-size:0.7rem;">Phase 15 // Continuous Kinetics · RECIST 1.1 · Molecular Lead-Time</span>
      </div>

      <div class="monitoring-subtabs" style="display:flex; gap:0.25rem; flex-wrap:wrap;">
        <button class="monitoring-tab active" data-tab="timeline"><i data-lucide="clock" style="width:12px; height:12px;"></i> Patient Timeline</button>
        <button class="monitoring-tab" data-tab="trajectory"><i data-lucide="trending-up" style="width:12px; height:12px;"></i> Tumor Trajectory</button>
        <button class="monitoring-tab" data-tab="cycles"><i data-lucide="repeat" style="width:12px; height:12px;"></i> Treatment Cycles</button>
        <button class="monitoring-tab" data-tab="toxicity"><i data-lucide="alert-triangle" style="width:12px; height:12px;"></i> Toxicity Trajectory</button>
        <button class="monitoring-tab" data-tab="biomarkers"><i data-lucide="dna" style="width:12px; height:12px;"></i> Biomarker Evolution</button>
        <button class="monitoring-tab" data-tab="response"><i data-lucide="check-circle" style="width:12px; height:12px;"></i> Response Status</button>
        <button class="monitoring-tab" data-tab="alerts"><i data-lucide="bell" style="width:12px; height:12px;"></i> Alert Stream</button>
      </div>

      <div id="monitoring-tab-body" style="flex:1; overflow-y:auto;"></div>
    </div>
  `;

  const btns = container.querySelectorAll('.monitoring-tab');
  const body = container.querySelector('#monitoring-tab-body');
  let active = 'timeline';

  btns.forEach(b => b.addEventListener('click', () => {
    btns.forEach(x => x.classList.remove('active'));
    b.classList.add('active');
    active = b.dataset.tab;
    renderSub(body, active);
  }));

  renderSub(body, active);
  if (typeof lucide !== 'undefined') lucide.createIcons();
}

function renderSub(c, t) {
  if (t === 'timeline') renderTimelineView(c);
  else if (t === 'trajectory') renderTrajectoryView(c);
  else if (t === 'cycles') renderCyclesView(c);
  else if (t === 'toxicity') renderToxicityView(c);
  else if (t === 'biomarkers') renderBiomarkersView(c);
  else if (t === 'response') renderResponseView(c);
  else if (t === 'alerts') renderAlertsView(c);
}

// ── 1. Patient Timeline ────────────────────────────────────────────────────
function renderTimelineView(c) {
  c.innerHTML = `
    <div class="panel-card" style="padding:0.75rem;">
      <div style="display:flex; align-items:center; gap:0.5rem; margin-bottom:0.5rem;">
        <i data-lucide="clock" style="width:14px; height:14px; color:var(--cyan);"></i>
        <span style="font-weight:600; font-size:0.85rem;">Longitudinal Clinical Event Stream (365 Days)</span>
        <button id="btn-fetch-timeline" class="btn-sm" style="margin-left:auto;"><i data-lucide="refresh-cw" style="width:11px; height:11px;"></i> Synchronize Timeline</button>
      </div>
      <p class="text-muted" style="font-size:0.72rem; margin-bottom:0.6rem;">
        Sequenced multi-stream clinical record: Diagnosis, Systemic Therapy Cycles, Interval Debulking Surgery, Restaging Scans, Maintenance, and Molecular Recurrence.
      </p>
      <div id="timeline-stream-container">
        <span class="text-muted" style="font-size:0.72rem;">Loading longitudinal events...</span>
      </div>
    </div>
  `;

  const btn = c.querySelector('#btn-fetch-timeline');
  const loadData = async () => {
    btn.disabled = true;
    try {
      const res = await fetch('/api/v1/python/monitoring/timeline', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: monitoringBody()
      });
      const data = await res.json();
      const events = data.result?.timeline || [];
      const out = c.querySelector('#timeline-stream-container');

      if (!events.length) {
        out.innerHTML = `<span class="text-muted" style="font-size:0.72rem;">No timeline events recorded.</span>`;
        return;
      }

      out.innerHTML = `
        <div style="display:flex; flex-direction:column; gap:0.4rem; position:relative; padding-left:1.2rem; border-left:2px solid rgba(0,255,255,0.15);">
          ${events.map(ev => {
            const catColors = {
              diagnosis: '#38bdf8',
              treatment: '#4ade80',
              toxicity: '#f87171',
              imaging: '#c084fc',
              milestone: '#fbbf24',
              genomics: '#a78bfa',
              lab: '#2dd4bf'
            };
            const col = catColors[ev.category] || 'var(--cyan)';
            return `
              <div style="position:relative; background:rgba(255,255,255,0.015); border:1px solid rgba(0,255,255,0.08); border-radius:5px; padding:0.45rem 0.6rem;">
                <div style="position:absolute; left:-1.55rem; top:0.5rem; width:8px; height:8px; border-radius:50%; background:${escapeHtml(col)}; box-shadow:0 0 8px ${escapeHtml(col)};"></div>
                <div style="display:flex; align-items:center; gap:0.4rem; margin-bottom:0.2rem;">
                  <span style="font-size:0.65rem; font-weight:700; color:var(--text-secondary); min-width:48px;">Day ${escapeHtml(ev.day)}</span>
                  <span style="font-size:0.65rem; color:var(--text-secondary);">${escapeHtml(ev.date || '')}</span>
                  <span style="font-size:0.6rem; padding:1px 5px; border-radius:3px; background:rgba(255,255,255,0.05); color:${escapeHtml(col)}; text-transform:uppercase; font-weight:600;">${escapeHtml(ev.category)}</span>
                  <strong style="font-size:0.75rem; color:var(--text-primary); margin-left:0.2rem;">${escapeHtml(ev.title)}</strong>
                </div>
                <div style="font-size:0.7rem; color:var(--text-secondary); line-height:1.3;">${escapeHtml(ev.details)}</div>
              </div>
            `;
          }).join('')}
        </div>
      `;
    } catch (e) {
      console.error('[MONITORING TIMELINE]', e);
    } finally {
      btn.disabled = false;
      if (typeof lucide !== 'undefined') lucide.createIcons();
    }
  };

  btn.addEventListener('click', loadData);
  loadData();
  if (typeof lucide !== 'undefined') lucide.createIcons();
}

// ── 2. Tumor Trajectory ────────────────────────────────────────────────────
function renderTrajectoryView(c) {
  c.innerHTML = `
    <div class="panel-card" style="padding:0.75rem;">
      <div style="display:flex; align-items:center; gap:0.5rem; margin-bottom:0.5rem; flex-wrap:wrap;">
        <i data-lucide="trending-up" style="width:14px; height:14px; color:var(--cyan);"></i>
        <span style="font-weight:600; font-size:0.85rem;">Tumor Volumetric Trajectory & Kinetics</span>
        <button id="btn-fetch-trajectory" class="btn-sm" style="margin-left:auto;"><i data-lucide="refresh-cw" style="width:11px; height:11px;"></i> Synchronize Trajectory</button>
      </div>
      <div id="trajectory-stats" style="display:grid; grid-template-columns:repeat(4, 1fr); gap:0.5rem; margin-bottom:0.75rem;">
        <div style="border:1px solid rgba(0,255,255,0.1); border-radius:6px; padding:0.5rem; text-align:center;">
          <div style="font-size:0.65rem; color:var(--text-secondary);">Baseline Volume</div>
          <div style="font-size:1.2rem; font-weight:700; color:var(--cyan);" id="traj-base-vol">—</div>
          <div style="font-size:0.65rem; color:var(--text-secondary);">First recorded</div>
        </div>
        <div style="border:1px solid rgba(74,222,128,0.2); border-radius:6px; padding:0.5rem; text-align:center;">
          <div style="font-size:0.65rem; color:var(--text-secondary);">Nadir Volume</div>
          <div style="font-size:1.2rem; font-weight:700; color:#4ade80;" id="traj-nadir-vol">—</div>
          <div style="font-size:0.65rem; color:#4ade80;" id="traj-nadir-sub">—</div>
        </div>
        <div style="border:1px solid rgba(251,191,36,0.2); border-radius:6px; padding:0.5rem; text-align:center;">
          <div style="font-size:0.65rem; color:var(--text-secondary);">Current Volume</div>
          <div style="font-size:1.2rem; font-weight:700; color:var(--amber);" id="traj-cur-vol">—</div>
          <div style="font-size:0.65rem; color:var(--amber);" id="traj-cur-sub">—</div>
        </div>
        <div style="border:1px solid rgba(248,113,113,0.2); border-radius:6px; padding:0.5rem; text-align:center;">
          <div style="font-size:0.65rem; color:var(--text-secondary);">Current Velocity (dV/dt)</div>
          <div style="font-size:1.2rem; font-weight:700; color:#f87171;" id="traj-cur-vel">—</div>
          <div style="font-size:0.65rem; color:#f87171;" id="traj-vel-sub">—</div>
        </div>
      </div>

      <div style="border:1px solid rgba(0,255,255,0.08); border-radius:6px; padding:0.6rem;">
        <div style="font-size:0.72rem; font-weight:600; color:var(--cyan); margin-bottom:0.4rem;">Volumetric Checkpoint Telemetry</div>
        <table style="width:100%; font-size:0.72rem; border-collapse:collapse;">
          <thead>
            <tr style="color:var(--text-secondary); border-bottom:1px solid rgba(0,255,255,0.1);">
              <th style="text-align:left; padding:4px;">Day</th>
              <th>Event / Scan</th>
              <th>Volume (cm³)</th>
              <th>Δ from Baseline</th>
              <th>Velocity</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody id="table-trajectory-body">
            <tr>
              <td colspan="6" style="padding:12px; text-align:center; color:var(--text-muted);">Synchronizing trajectory telemetry...</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  `;

  const btn = c.querySelector('#btn-fetch-trajectory');
  const loadTrajectory = async () => {
    btn.disabled = true;
    try {
      const res = await fetch('/api/v1/python/monitoring/response', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: monitoringBody()
      });
      const data = await res.json();
      const r = data.result || {};
      const traj = Array.isArray(r.trajectory) ? r.trajectory : (r.trajectory?.points || []);
      const resp = r.response || {};

      if (resp.baselineVolume != null) {
        c.querySelector('#traj-base-vol').innerHTML = `${escapeHtml(resp.baselineVolume.toFixed(1))} <span style="font-size:0.7rem;">cm³</span>`;
      }
      if (resp.nadirVolume != null) {
        c.querySelector('#traj-nadir-vol').innerHTML = `${escapeHtml(resp.nadirVolume.toFixed(1))} <span style="font-size:0.7rem;">cm³</span>`;
        c.querySelector('#traj-nadir-sub').textContent = resp.nadirDay != null ? `Day ${resp.nadirDay}` : '—';
      }
      if (resp.currentVolume != null) {
        c.querySelector('#traj-cur-vol').innerHTML = `${escapeHtml(resp.currentVolume.toFixed(1))} <span style="font-size:0.7rem;">cm³</span>`;
        c.querySelector('#traj-cur-sub').textContent = resp.currentStatus || '—';
      }
      if (resp.currentVelocity != null) {
        const velSign = resp.currentVelocity >= 0 ? '+' : '';
        c.querySelector('#traj-cur-vel').innerHTML = `${escapeHtml(velSign)}${escapeHtml(resp.currentVelocity.toFixed(2))} <span style="font-size:0.7rem;">cm³/day</span>`;
      }

      const tbody = c.querySelector('#table-trajectory-body');
      if (tbody && traj.length) {
        tbody.innerHTML = traj.map(row => {
          const deltaSign = (row.pctChange || 0) >= 0 ? '+' : '';
          const deltaStr = `${deltaSign}${(row.pctChange || 0).toFixed(1)}%`;
          const velSign = (row.velocity || 0) >= 0 ? '+' : '';
          const velStr = `${velSign}${(row.velocity || 0).toFixed(2)}`;
          return `
            <tr style="border-bottom:1px solid rgba(255,255,255,0.03);">
              <td style="padding:4px; font-weight:600; color:var(--cyan);">Day ${escapeHtml(row.day)}</td>
              <td style="padding:4px;">${escapeHtml(row.eventTitle || 'Restaging Scan')}</td>
              <td style="padding:4px; text-align:center; font-weight:700;">${escapeHtml(row.volume.toFixed(1))}</td>
              <td style="padding:4px; text-align:center; color:${escapeHtml(deltaStr.startsWith('-') ? '#4ade80' : '#f87171')};">${escapeHtml(deltaStr)}</td>
              <td style="padding:4px; text-align:center;">${escapeHtml(velStr)}</td>
              <td style="padding:4px; text-align:center;"><span style="color:${escapeHtml(row.status === 'PD from Nadir' ? '#f87171' : '#4ade80')};">${escapeHtml(row.status || 'Evaluation')}</span></td>
            </tr>
          `;
        }).join('');
      }
    } catch (e) {
      console.error('[TRAJECTORY FETCH ERROR]', e);
    } finally {
      btn.disabled = false;
      if (typeof lucide !== 'undefined') lucide.createIcons();
    }
  };

  btn.addEventListener('click', loadTrajectory);
  loadTrajectory();
  if (typeof lucide !== 'undefined') lucide.createIcons();
}

// ── 3. Treatment Cycles ────────────────────────────────────────────────────
function renderCyclesView(c) {
  const cycles = patientEvents().filter(ev => ev.category === 'treatment');
  const intensities = cycles.map(ev => ev.metrics?.doseIntensity).filter(v => v !== undefined && v !== null);
  const avgRdi = intensities.length ? `${((intensities.reduce((a, b) => a + b, 0) / intensities.length) * 100).toFixed(1)}%` : '—';

  c.innerHTML = `
    <div class="panel-card" style="padding:0.75rem;">
      <div style="display:flex; align-items:center; gap:0.5rem; margin-bottom:0.5rem;">
        <i data-lucide="repeat" style="width:14px; height:14px; color:var(--cyan);"></i>
        <span style="font-weight:600; font-size:0.85rem;">Systemic Treatment Cycle Tracking & Relative Dose Intensity (RDI)</span>
      </div>
      ${cycles.length ? `
      <div style="display:grid; grid-template-columns:1fr 1fr; gap:0.5rem; margin-bottom:0.75rem;">
        <div style="border:1px solid rgba(0,255,255,0.1); border-radius:6px; padding:0.5rem; text-align:center;">
          <div style="font-size:0.65rem; color:var(--text-secondary);">Recorded Treatment Events</div>
          <div style="font-size:1.2rem; font-weight:700; color:var(--cyan);">${escapeHtml(cycles.length)}</div>
        </div>
        <div style="border:1px solid rgba(74,222,128,0.2); border-radius:6px; padding:0.5rem; text-align:center;">
          <div style="font-size:0.65rem; color:var(--text-secondary);">Average RDI</div>
          <div style="font-size:1.2rem; font-weight:700; color:#4ade80;">${escapeHtml(avgRdi)}</div>
        </div>
      </div>
      <div style="display:flex; flex-direction:column; gap:0.35rem; font-size:0.72rem;">
        ${cycles.map(ev => `
          <div style="display:flex; align-items:center; gap:0.5rem; padding:0.35rem 0.5rem; background:rgba(0,255,255,0.02); border:1px solid rgba(0,255,255,0.06); border-radius:4px;">
            <strong style="color:var(--cyan); min-width:160px;">${escapeHtml(ev.title || 'Treatment')}</strong>
            <span style="color:var(--text-secondary); min-width:60px;">Day ${escapeHtml(ev.day)}</span>
            <span style="font-weight:700; min-width:50px; color:#4ade80;">${ev.metrics?.doseIntensity != null ? `${escapeHtml((ev.metrics.doseIntensity * 100).toFixed(0))}%` : '—'}</span>
            <span style="color:var(--text-secondary); flex:1;">${escapeHtml(ev.details || '')}</span>
          </div>
        `).join('')}
      </div>` : NO_RECORD}
    </div>
  `;
  if (typeof lucide !== 'undefined') lucide.createIcons();
}

// ── 4. Toxicity Trajectory ─────────────────────────────────────────────────
function renderToxicityView(c) {
  const events = patientEvents().filter(ev => ev.category === 'toxicity' || ev.metrics?.ctcaeGrade != null);
  const grades = events.map(ev => ev.metrics?.ctcaeGrade).filter(g => g !== undefined && g !== null);

  c.innerHTML = `
    <div class="panel-card" style="padding:0.75rem;">
      <div style="display:flex; align-items:center; gap:0.5rem; margin-bottom:0.5rem;">
        <i data-lucide="alert-triangle" style="width:14px; height:14px; color:var(--amber);"></i>
        <span style="font-weight:600; font-size:0.85rem;">Longitudinal CTCAE v5.0 Toxicity Burden</span>
      </div>
      ${events.length ? `
      <div style="display:grid; grid-template-columns:1fr 1fr; gap:0.5rem; margin-bottom:0.75rem;">
        <div style="border:1px solid rgba(0,255,255,0.1); border-radius:6px; padding:0.5rem; text-align:center;">
          <div style="font-size:0.65rem; color:var(--text-secondary);">Max Recorded Grade</div>
          <div style="font-size:1.2rem; font-weight:700; color:var(--amber);">${grades.length ? `Grade ${escapeHtml(Math.max(...grades))}` : '—'}</div>
        </div>
        <div style="border:1px solid rgba(0,255,255,0.1); border-radius:6px; padding:0.5rem; text-align:center;">
          <div style="font-size:0.65rem; color:var(--text-secondary);">Grade 3+ Events</div>
          <div style="font-size:1.2rem; font-weight:700;">${escapeHtml(grades.filter(g => g >= 3).length)}</div>
        </div>
      </div>
      <div style="display:flex; flex-direction:column; gap:0.35rem; font-size:0.72rem;">
        ${events.map(ev => `
          <div style="display:flex; align-items:center; gap:0.5rem; padding:0.35rem 0.5rem; background:rgba(251,191,36,0.02); border:1px solid rgba(251,191,36,0.1); border-radius:4px;">
            <strong style="color:var(--cyan); min-width:60px;">Day ${escapeHtml(ev.day)}</strong>
            <span style="font-weight:600; min-width:140px;">${escapeHtml(ev.title || 'Toxicity')}</span>
            <span style="color:var(--amber); font-weight:700; min-width:60px;">${ev.metrics?.ctcaeGrade != null ? `Grade ${escapeHtml(ev.metrics.ctcaeGrade)}` : '—'}</span>
            <span style="color:var(--text-secondary); flex:1;">${escapeHtml(ev.details || '')}</span>
          </div>
        `).join('')}
      </div>` : '<span class="text-muted" style="font-size:0.72rem;">No toxicity events on this patient\'s record.</span>'}
    </div>
  `;
  if (typeof lucide !== 'undefined') lucide.createIcons();
}

// ── 5. Biomarker Evolution ─────────────────────────────────────────────────
function renderBiomarkersView(c) {
  const series = (key) => patientEvents()
    .filter(ev => ev.metrics?.[key] !== undefined && ev.metrics?.[key] !== null)
    .map(ev => ({ day: ev.day, value: Number(ev.metrics[key]) }));

  const card = (title, key, unit) => {
    const points = series(key);
    if (!points.length) {
      return `<div style="border:1px solid rgba(0,255,255,0.15); border-radius:6px; padding:0.6rem;">
        <strong style="font-size:0.75rem; color:var(--cyan);">${escapeHtml(title)}</strong>
        <div style="font-size:0.68rem; color:var(--text-secondary); margin-top:0.3rem;">Not on this patient's record.</div>
      </div>`;
    }
    const nadir = points.reduce((low, p) => (p.value < low.value ? p : low), points[0]);
    const first = points[0];
    const last = points[points.length - 1];
    return `<div style="border:1px solid rgba(0,255,255,0.15); border-radius:6px; padding:0.6rem;">
      <strong style="font-size:0.75rem; color:var(--cyan);">${escapeHtml(title)}</strong>
      <div style="font-size:0.68rem; color:var(--text-secondary); margin-top:0.3rem;">
        First: <strong>${escapeHtml(first.value)} ${escapeHtml(unit)}</strong> (Day ${escapeHtml(first.day)}) → Lowest: <strong>${escapeHtml(nadir.value)} ${escapeHtml(unit)}</strong> (Day ${escapeHtml(nadir.day)}) → Latest: <strong>${escapeHtml(last.value)} ${escapeHtml(unit)}</strong> (Day ${escapeHtml(last.day)})
      </div>
    </div>`;
  };

  c.innerHTML = `
    <div class="panel-card" style="padding:0.75rem;">
      <div style="display:flex; align-items:center; gap:0.5rem; margin-bottom:0.5rem;">
        <i data-lucide="dna" style="width:14px; height:14px; color:var(--cyan);"></i>
        <span style="font-weight:600; font-size:0.85rem;">Recorded Biomarker Series</span>
      </div>
      <div style="display:grid; grid-template-columns:1fr 1fr; gap:0.75rem;">
        ${card('Serum CA-125', 'ca125', 'U/mL')}
        ${card('ctDNA VAF', 'ctdnaVaf', '%')}
      </div>
    </div>
  `;
  if (typeof lucide !== 'undefined') lucide.createIcons();
}

// ── 6. Response Classification ─────────────────────────────────────────────
function renderResponseView(c) {
  c.innerHTML = `
    <div class="panel-card" style="padding:0.75rem;">
      <div style="display:flex; align-items:center; gap:0.5rem; margin-bottom:0.5rem;">
        <i data-lucide="check-circle" style="width:14px; height:14px; color:#4ade80;"></i>
        <span style="font-weight:600; font-size:0.85rem;">RECIST 1.1 Response Status</span>
      </div>
      <div id="response-status-body"><span class="text-muted" style="font-size:0.72rem;">Loading...</span></div>
    </div>
  `;
  if (typeof lucide !== 'undefined') lucide.createIcons();

  (async () => {
    const out = c.querySelector('#response-status-body');
    try {
      const res = await fetch('/api/v1/python/monitoring/response', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: monitoringBody()
      });
      const data = await res.json();
      const r = data.result || {};
      if (r.status === 'NO_RECORD') {
        out.innerHTML = NO_RECORD;
        return;
      }
      const resp = r.response || {};
      const tile = (label, value) => `
        <div style="border:1px solid rgba(0,255,255,0.1); border-radius:6px; padding:0.5rem; text-align:center;">
          <div style="font-size:0.65rem; color:var(--text-secondary);">${escapeHtml(label)}</div>
          <div style="font-size:1.3rem; font-weight:700;">${escapeHtml(value ?? '—')}</div>
        </div>`;
      out.innerHTML = `<div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(140px, 1fr)); gap:0.5rem;">
        ${tile('Best Overall Response', resp.bestOverallResponse)}
        ${tile('Current RECIST Status', resp.currentStatus)}
      </div>`;
    } catch (e) {
      out.innerHTML = '<span class="text-muted" style="font-size:0.72rem;">Monitoring service could not be reached.</span>';
      console.error('[RESPONSE FETCH ERROR]', e);
    }
  })();
}

// ── 7. Alert Stream ────────────────────────────────────────────────────────
function renderAlertsView(c) {
  c.innerHTML = `
    <div class="panel-card" style="padding:0.75rem;">
      <div style="display:flex; align-items:center; gap:0.5rem; margin-bottom:0.5rem;">
        <i data-lucide="bell" style="width:14px; height:14px; color:var(--cyan);"></i>
        <span style="font-weight:600; font-size:0.85rem;">Clinical Alert & Early Warning Stream</span>
        <button id="btn-fetch-alerts" class="btn-sm" style="margin-left:auto;"><i data-lucide="refresh-cw" style="width:11px; height:11px;"></i> Refresh Alerts</button>
      </div>
      <div id="alerts-stream-container">
        <span class="text-muted" style="font-size:0.72rem;">Loading prioritized clinical alerts...</span>
      </div>
    </div>
  `;

  const btn = c.querySelector('#btn-fetch-alerts');
  const loadAlerts = async () => {
    btn.disabled = true;
    try {
      const res = await fetch('/api/v1/python/monitoring/alerts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: monitoringBody()
      });
      const data = await res.json();
      const alerts = data.result?.alerts || [];
      const out = c.querySelector('#alerts-stream-container');

      if (!alerts.length) {
        out.innerHTML = `<span class="text-muted" style="font-size:0.72rem;">No active clinical alerts.</span>`;
        return;
      }

      out.innerHTML = `
        <div style="display:flex; flex-direction:column; gap:0.45rem;">
          ${alerts.map(a => {
            const isCrit = a.severity === 'CRITICAL';
            const isWarn = a.severity === 'WARNING';
            const badgeBg = isCrit ? 'rgba(248,113,113,0.15)' : isWarn ? 'rgba(251,191,36,0.15)' : 'rgba(74,222,128,0.15)';
            const badgeCol = isCrit ? '#f87171' : isWarn ? '#fbbf24' : '#4ade80';
            const borderCol = isCrit ? 'rgba(248,113,113,0.3)' : isWarn ? 'rgba(251,191,36,0.2)' : 'rgba(0,255,255,0.1)';

            return `
              <div style="border:1px solid ${escapeHtml(borderCol)}; border-radius:5px; padding:0.5rem 0.65rem; background:rgba(255,255,255,0.015);">
                <div style="display:flex; align-items:center; gap:0.4rem; margin-bottom:0.25rem;">
                  <span style="font-size:0.62rem; padding:1px 6px; border-radius:3px; background:${escapeHtml(badgeBg)}; color:${escapeHtml(badgeCol)}; font-weight:700;">${escapeHtml(a.severity)}</span>
                  <span style="font-size:0.65rem; color:var(--text-secondary); font-family:monospace;">${escapeHtml(a.id)}</span>
                  <strong style="font-size:0.75rem; color:var(--text-primary); margin-left:0.2rem;">${escapeHtml(a.title)}</strong>
                </div>
                <div style="font-size:0.7rem; color:var(--text-secondary); margin-bottom:0.25rem;">${escapeHtml(a.message)}</div>
                <div style="font-size:0.68rem; color:${escapeHtml(badgeCol)};"><strong>Recommendation:</strong> ${escapeHtml(a.actionableRecommendation)}</div>
              </div>
            `;
          }).join('')}
        </div>
      `;
    } catch (e) {
      console.error('[MONITORING ALERTS]', e);
    } finally {
      btn.disabled = false;
      if (typeof lucide !== 'undefined') lucide.createIcons();
    }
  };

  btn.addEventListener('click', loadAlerts);
  loadAlerts();
  if (typeof lucide !== 'undefined') lucide.createIcons();
}
