/**
 * PERSEPHONE Response Intelligence (Tab 13)
 *
 * Shows what the record supports and nothing more:
 * - HRD, TMB and MSI status against established cut-offs, with the reason for each call
 * - the imaging, pathology and monitoring values the record provides
 * Response rate, disease control, progression-free survival, kinetics and resistance risk are shown as not
 * available, with the reason: no model in PERSEPHONE has been trained or validated on patient outcomes for them.
 * Resistance to a proposed drug is checked by the evidence pipeline against curated sources.
 */

import { escapeHtml } from '../../utils/escape.js';
import { patientStore } from '../../state/patient.store.js';

const MUTED = 'font-size:0.68rem; color:var(--text-muted); line-height:1.4;';

export function renderResponseIntelligence(container) {
  const patient = patientStore.getActivePatient();

  container.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:1rem; padding:0.5rem;">
      <div style="display:flex; align-items:center; gap:0.5rem; flex-wrap:wrap;">
        <i data-lucide="zap" style="width:18px; height:18px; color:var(--cyan);"></i>
        <span class="glow-cyan-text" style="font-weight:600; font-size:0.95rem;">Response Intelligence</span>
        <span style="display:inline-flex; align-items:center; gap:4px; padding:2px 8px; border-radius:4px; font-size:0.65rem; font-weight:600; background:rgba(251,191,36,0.1); border:1px solid rgba(251,191,36,0.3); color:var(--amber);">
          NO OUTCOME-VALIDATED MODEL
        </span>
      </div>
      <div style="background:rgba(251,191,36,0.05); border-left:3px solid var(--amber); padding:0.4rem 0.6rem; font-size:0.7rem; color:var(--text-secondary);">
        This tab reports biomarker status from the record against established cut-offs. It does not estimate response rates, survival, tumor kinetics or resistance risk, because no model for them has been validated on patient outcomes. Missing values stay missing.
      </div>

      <div class="response-subtabs" style="display:flex; gap:0.25rem; flex-wrap:wrap;">
        <button class="response-tab active" data-tab="prediction"><i data-lucide="target" style="width:12px; height:12px;"></i> Response Prediction</button>
        <button class="response-tab" data-tab="biomarkers"><i data-lucide="dna" style="width:12px; height:12px;"></i> Biomarker Status</button>
        <button class="response-tab" data-tab="kinetics"><i data-lucide="activity" style="width:12px; height:12px;"></i> Response Kinetics</button>
        <button class="response-tab" data-tab="resistance"><i data-lucide="shield-alert" style="width:12px; height:12px;"></i> Resistance</button>
      </div>

      <div id="response-tab-body" style="flex:1; overflow-y:auto;"></div>
    </div>
  `;

  const btns = container.querySelectorAll('.response-tab');
  const body = container.querySelector('#response-tab-body');
  btns.forEach(b => b.addEventListener('click', () => {
    btns.forEach(x => x.classList.remove('active'));
    b.classList.add('active');
    renderSub(body, b.dataset.tab, patient);
  }));

  renderSub(body, 'prediction', patient);
  if (typeof lucide !== 'undefined') lucide.createIcons();
}

function renderSub(c, tab, patient) {
  if (tab === 'prediction') renderPredictionView(c, patient);
  else if (tab === 'biomarkers') renderBiomarkersView(c, patient);
  else if (tab === 'kinetics') renderKineticsView(c, patient);
  else if (tab === 'resistance') renderResistanceView(c, patient);
}

// What the record holds, in the shape the response module reads. Absent values are left out, never filled in.
function payloadFor(patient, drug) {
  const genomics = {};
  if (patient.variants && patient.variants.length) genomics.variants = patient.variants;
  if (patient.hrd_score !== null && patient.hrd_score !== undefined && patient.hrd_score !== '') genomics.hrd_score = patient.hrd_score;
  if (patient.tmb !== null && patient.tmb !== undefined && patient.tmb !== '') genomics.tmb = patient.tmb;
  const msi = patient.msi_status || patient.genomics?.msi_status;
  if (msi) genomics.msi_status = msi;
  const monitoring = {};
  if (patient.tumor_volume !== null && patient.tumor_volume !== undefined && patient.tumor_volume !== '') monitoring.current_volume = patient.tumor_volume;
  return { patientId: patient.id, proposed_drug: drug || null, genomics, monitoring };
}

async function post(path, payload) {
  const res = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || `The request failed (${res.status}).`);
  return data.result || {};
}

// Puts "Not available" in a tile, or the value if the runtime ever returns a measured one.
function showResult(c, id, result, format) {
  const el = c.querySelector(`#${id}`);
  if (!el) return;
  el.textContent = result && result.value !== null && result.value !== undefined ? format(result.value) : 'Not available';
}

function showReason(c, id, result) {
  const el = c.querySelector(`#${id}`);
  if (el) el.textContent = result?.reason || '';
}

function showError(c, id, err) {
  const el = c.querySelector(`#${id}`);
  if (el) el.textContent = `Could not be checked: ${err.message}`;
}

function tile(id, label, color) {
  return `
    <div style="border:1px solid rgba(255,255,255,0.1); border-radius:6px; padding:0.6rem;">
      <div style="font-size:0.68rem; color:var(--text-secondary);">${escapeHtml(label)}</div>
      <div style="font-size:1.1rem; font-weight:700; color:${escapeHtml(color)}; margin:0.2rem 0;" id="${escapeHtml(id)}">—</div>
    </div>`;
}

// ── 1. Response prediction ──────────────────────────────────────────────────
function renderPredictionView(c, patient) {
  c.innerHTML = `
    <div class="panel-card" style="padding:0.75rem; display:flex; flex-direction:column; gap:0.6rem;">
      <div style="display:flex; align-items:center; gap:0.5rem; flex-wrap:wrap;">
        <i data-lucide="target" style="width:14px; height:14px; color:var(--cyan);"></i>
        <span style="font-weight:600; font-size:0.85rem;">Response prediction</span>
        <span style="font-size:0.7rem; color:var(--text-secondary);">Proposed drug: <strong>${escapeHtml(patient.proposedDrug || 'none recorded')}</strong></span>
        <button id="btn-predict-response" class="btn-sm" style="margin-left:auto;"><i data-lucide="refresh-cw" style="width:11px; height:11px;"></i> Check</button>
      </div>
      <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(180px, 1fr)); gap:0.6rem;">
        <div style="border:1px solid rgba(0,255,255,0.2); border-radius:6px; padding:0.6rem;">
          <div style="font-size:0.68rem; color:var(--text-secondary);">Objective response rate</div>
          <div style="font-size:1.1rem; font-weight:700; color:var(--cyan); margin:0.2rem 0;" id="val-orr">—</div>
        </div>
        <div style="border:1px solid rgba(74,222,128,0.2); border-radius:6px; padding:0.6rem;">
          <div style="font-size:0.68rem; color:var(--text-secondary);">Disease control rate</div>
          <div style="font-size:1.1rem; font-weight:700; color:#4ade80; margin:0.2rem 0;" id="val-dcr">—</div>
        </div>
        <div style="border:1px solid rgba(168,85,247,0.2); border-radius:6px; padding:0.6rem;">
          <div style="font-size:0.68rem; color:var(--text-secondary);">Progression-free survival</div>
          <div style="font-size:1.1rem; font-weight:700; color:#c084fc; margin:0.2rem 0;" id="val-pfs">—</div>
        </div>
        <div style="border:1px solid rgba(251,191,36,0.2); border-radius:6px; padding:0.6rem;">
          <div style="font-size:0.68rem; color:var(--text-secondary);">Depth of response</div>
          <div style="font-size:1.1rem; font-weight:700; color:var(--amber); margin:0.2rem 0;" id="val-depth">—</div>
        </div>
      </div>
      <p style="${escapeHtml(MUTED)}" id="prediction-reason">Click Check to ask the runtime.</p>
      <div>
        <div style="font-size:0.72rem; font-weight:600; color:var(--cyan); margin-bottom:0.3rem;">Values on file</div>
        <ul style="font-size:0.68rem; color:var(--text-secondary); padding-left:1rem; margin:0;" id="list-observed"><li>Not checked yet.</li></ul>
      </div>
    </div>
  `;

  const btn = c.querySelector('#btn-predict-response');
  btn.addEventListener('click', async () => {
    btn.disabled = true;
    try {
      const r = await post('/api/v1/python/response/predict', payloadFor(patient, patient.proposedDrug));
      const pred = r.prediction || {};
      showResult(c, 'val-orr', pred.predicted_orr, (v) => `${(v * 100).toFixed(1)}%`);
      showResult(c, 'val-dcr', pred.predicted_dcr, (v) => `${(v * 100).toFixed(1)}%`);
      showResult(c, 'val-pfs', pred.predicted_pfs_days, (v) => `${v.toFixed(0)} days`);
      showResult(c, 'val-depth', pred.predicted_depth_of_response, (v) => `${v.toFixed(1)}%`);
      showReason(c, 'prediction-reason', pred.predicted_orr);
      const observed = r.classification?.evidence_basis || [];
      c.querySelector('#list-observed').innerHTML = observed.length
        ? observed.map(item => `<li>${escapeHtml(item)}</li>`).join('')
        : '<li>No imaging or monitoring values on file.</li>';
    } catch (err) {
      showError(c, 'prediction-reason', err);
    } finally {
      btn.disabled = false;
    }
  });
  if (typeof lucide !== 'undefined') lucide.createIcons();
}

// ── 2. Biomarker status ─────────────────────────────────────────────────────
function renderBiomarkersView(c, patient) {
  c.innerHTML = `
    <div class="panel-card" style="padding:0.75rem; display:flex; flex-direction:column; gap:0.6rem;">
      <div style="display:flex; align-items:center; gap:0.5rem;">
        <i data-lucide="dna" style="width:14px; height:14px; color:var(--cyan);"></i>
        <span style="font-weight:600; font-size:0.85rem;">Biomarker status from the record</span>
        <button id="btn-fetch-biomarkers" class="btn-sm" style="margin-left:auto;"><i data-lucide="refresh-cw" style="width:11px; height:11px;"></i> Check</button>
      </div>
      <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(180px, 1fr)); gap:0.6rem;">
        ${tile('bio-hrd', 'HRD status (score of 42 or more, or a pathogenic BRCA1/2 variant)', '#4ade80')}
        ${tile('bio-tmb', 'TMB (high at 10 or more mut/Mb)', 'var(--cyan)')}
        ${tile('bio-msi', 'MSI status (as reported)', 'var(--cyan)')}
        ${tile('val-cas', 'Composite actionability score', 'var(--amber)')}
      </div>
      <div>
        <div style="font-size:0.72rem; font-weight:600; color:var(--cyan); margin-bottom:0.3rem;">Why</div>
        <ul style="font-size:0.68rem; color:var(--text-secondary); padding-left:1rem; margin:0;" id="list-biomarker-basis"><li>Not checked yet.</li></ul>
      </div>
      <p style="${escapeHtml(MUTED)}" id="bio-missing"></p>
      <p style="${escapeHtml(MUTED)}" id="cas-reason"></p>
    </div>
  `;

  const btn = c.querySelector('#btn-fetch-biomarkers');
  btn.addEventListener('click', async () => {
    btn.disabled = true;
    try {
      const r = await post('/api/v1/python/response/biomarkers', payloadFor(patient, patient.proposedDrug));
      const gen = r.genomic?.metrics || {};
      c.querySelector('#bio-hrd').textContent = gen.hrd_status || 'not assessed';
      c.querySelector('#bio-tmb').textContent = gen.tmb_mut_per_mb != null ? `${gen.tmb_mut_per_mb} mut/Mb, ${gen.tmb_status}` : 'not assessed';
      c.querySelector('#bio-msi').textContent = gen.msi_status || 'not assessed';
      showResult(c, 'val-cas', r.composite, (v) => v.toFixed(2));
      const basis = r.genomic?.evidence_basis || [];
      c.querySelector('#list-biomarker-basis').innerHTML = basis.length
        ? basis.map(item => `<li>${escapeHtml(item)}</li>`).join('')
        : '<li>The record has no HRD score, BRCA result, TMB or MSI status.</li>';
      const missing = r.genomic?.missing_inputs || [];
      c.querySelector('#bio-missing').textContent = missing.length ? `Not in the record: ${missing.join(', ')}.` : '';
      showReason(c, 'cas-reason', r.composite);
    } catch (err) {
      showError(c, 'bio-missing', err);
    } finally {
      btn.disabled = false;
    }
  });
  if (typeof lucide !== 'undefined') lucide.createIcons();
}

// ── 3. Response kinetics ────────────────────────────────────────────────────
function renderKineticsView(c, patient) {
  c.innerHTML = `
    <div class="panel-card" style="padding:0.75rem; display:flex; flex-direction:column; gap:0.6rem;">
      <div style="display:flex; align-items:center; gap:0.5rem;">
        <i data-lucide="activity" style="width:14px; height:14px; color:var(--cyan);"></i>
        <span style="font-weight:600; font-size:0.85rem;">Response kinetics</span>
        <button id="btn-run-kinetics" class="btn-sm" style="margin-left:auto;"><i data-lucide="refresh-cw" style="width:11px; height:11px;"></i> Check</button>
      </div>
      <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(160px, 1fr)); gap:0.6rem;">
        <div style="border:1px solid rgba(0,255,255,0.2); border-radius:6px; padding:0.5rem; text-align:center;">
          <div style="font-size:0.65rem; color:var(--text-secondary);">Clearance rate</div>
          <div style="font-size:1.1rem; font-weight:700; color:var(--cyan);" id="kin-kc">—</div>
        </div>
        <div style="border:1px solid rgba(74,222,128,0.2); border-radius:6px; padding:0.5rem; text-align:center;">
          <div style="font-size:0.65rem; color:var(--text-secondary);">Time to nadir</div>
          <div style="font-size:1.1rem; font-weight:700; color:#4ade80;" id="kin-tnadir">—</div>
        </div>
        <div style="border:1px solid rgba(251,191,36,0.2); border-radius:6px; padding:0.5rem; text-align:center;">
          <div style="font-size:0.65rem; color:var(--text-secondary);">Nadir volume</div>
          <div style="font-size:1.1rem; font-weight:700; color:var(--amber);" id="kin-vnadir">—</div>
        </div>
        <div style="border:1px solid rgba(248,113,113,0.2); border-radius:6px; padding:0.5rem; text-align:center;">
          <div style="font-size:0.65rem; color:var(--text-secondary);">Regrowth after nadir</div>
          <div style="font-size:1.1rem; font-weight:700; color:#f87171;" id="kin-rebound">—</div>
        </div>
      </div>
      <p style="${escapeHtml(MUTED)}" id="kin-observed"></p>
      <p style="${escapeHtml(MUTED)}" id="kin-reason">Click Check to ask the runtime. For response measured over time, see the monitoring timeline.</p>
    </div>
  `;

  const btn = c.querySelector('#btn-run-kinetics');
  btn.addEventListener('click', async () => {
    btn.disabled = true;
    try {
      const r = await post('/api/v1/python/response/predict', payloadFor(patient, patient.proposedDrug));
      const kin = r.kinetics || {};
      for (const [id, key] of [['kin-kc', 'clearance_rate_constant'], ['kin-tnadir', 'projected_time_to_nadir_days'], ['kin-vnadir', 'projected_nadir_volume_cm3']]) {
        showResult(c, id, { value: kin[key] }, (v) => String(v));
      }
      c.querySelector('#kin-rebound').textContent = 'Not available';
      c.querySelector('#kin-observed').textContent = kin.initial_volume_cm3 != null ? `Tumor volume on file: ${kin.initial_volume_cm3} cm³.` : 'No tumor volume on file.';
      showReason(c, 'kin-reason', kin);
    } catch (err) {
      showError(c, 'kin-reason', err);
    } finally {
      btn.disabled = false;
    }
  });
  if (typeof lucide !== 'undefined') lucide.createIcons();
}

// ── 4. Resistance ───────────────────────────────────────────────────────────
function renderResistanceView(c, patient) {
  c.innerHTML = `
    <div class="panel-card" style="padding:0.75rem; display:flex; flex-direction:column; gap:0.6rem;">
      <div style="display:flex; align-items:center; gap:0.5rem;">
        <i data-lucide="shield-alert" style="width:14px; height:14px; color:var(--cyan);"></i>
        <span style="font-weight:600; font-size:0.85rem;">Resistance</span>
        <button id="btn-analyze-resistance" class="btn-sm" style="margin-left:auto;"><i data-lucide="refresh-cw" style="width:11px; height:11px;"></i> Check</button>
      </div>
      <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(180px, 1fr)); gap:0.6rem;">
        ${tile('res-state', 'Resistance mechanisms', '#f87171')}
        ${tile('res-risk', 'Resistance risk', 'var(--amber)')}
        ${tile('res-ttar', 'Time to acquired resistance', 'var(--amber)')}
      </div>
      <p style="${escapeHtml(MUTED)}" id="res-reason">Click Check to ask the runtime.</p>
      <p style="${escapeHtml(MUTED)}">To check the proposed drug against curated resistance evidence for this patient's alterations, run the evidence pipeline in Research Intelligence.</p>
    </div>
  `;

  const btn = c.querySelector('#btn-analyze-resistance');
  btn.addEventListener('click', async () => {
    btn.disabled = true;
    try {
      const r = await post('/api/v1/python/response/resistance', payloadFor(patient, patient.proposedDrug));
      const det = r.detection || {};
      const esc = r.escape_prediction || {};
      const mechanisms = det.mechanisms || [];
      c.querySelector('#res-state').textContent = mechanisms.length ? mechanisms.map(m => m.mechanism_type || m.name || '').join(', ') : (det.state || 'Not assessed');
      showResult(c, 'res-risk', esc.resistance_risk, (v) => v.toFixed(2));
      showResult(c, 'res-ttar', esc.time_to_acquired_resistance_days, (v) => `${v.toFixed(0)} days`);
      showReason(c, 'res-reason', det);
    } catch (err) {
      showError(c, 'res-reason', err);
    } finally {
      btn.disabled = false;
    }
  });
  if (typeof lucide !== 'undefined') lucide.createIcons();
}
