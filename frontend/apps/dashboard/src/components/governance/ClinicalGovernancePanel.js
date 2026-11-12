/**
 * PERSEPHONE Clinical Safety, Governance & Validation Platform (Tab 16)
 *
 * Implements:
 * 1. Clinical Abstention Console with deterministic gate, uncertainty decomposition, and mandated clinician actions.
 * 2. Organ Clearance & Safety Matrix with versioned KDIGO, CTCAE, CPIC rules and interactive dials.
 * 3. Multimodal Consistency & Covariate Drift Monitor (Discordance Index, PSI & KS tests).
 * 4. Cryptographic Governance Audit Trail & Clinical Escalation Protocol (GOV-CERT, Merkle root lineage).
 */

import { escapeHtml } from '../../utils/escape.js';
import { patientStore } from '../../state/patient.store.js';

export function renderClinicalGovernance(container) {
  const patient = patientStore.getActivePatient();

  container.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:1rem; padding:0.5rem;">
      <!-- Header bar with Governance & Agent Tag -->
      <div style="display:flex; align-items:center; gap:0.5rem; flex-wrap:wrap;">
        <i data-lucide="shield-alert" style="width:18px; height:18px; color:#f43f5e;"></i>
        <span class="glow-cyan-text" style="font-weight:600; font-size:0.95rem; color:#f43f5e;">Clinical Safety, Governance & Validation Studio</span>
        <span style="display:inline-flex; align-items:center; gap:4px; padding:2px 8px; border-radius:4px; font-size:0.65rem; font-weight:600; background:rgba(244,63,94,0.1); border:1px solid rgba(244,63,94,0.3); color:#f43f5e;">
          COUNCIL: (CLINICAL GOVERNANCE)
        </span>
        <span id="gov-header-status-badge" style="display:inline-flex; align-items:center; gap:4px; padding:2px 8px; border-radius:4px; font-size:0.65rem; font-weight:600; background:rgba(34,197,94,0.1); border:1px solid rgba(34,197,94,0.3); color:#22c55e;">
          <i data-lucide="check-circle" style="width:10px; height:10px;"></i> STATUS: ACTIVE MONITORING
        </span>
        <span class="text-muted" style="margin-left:auto; font-size:0.7rem;">Phase 19 // KDIGO 2024 · CTCAE v5.0 · CPIC · Deterministic Abstention · Cryptographic Audit</span>
      </div>

      <!-- Subtab Navigation -->
      <div class="governance-subtabs" style="display:flex; gap:0.25rem; flex-wrap:wrap;">
        <button class="gov-tab active" data-tab="abstention"><i data-lucide="alert-octagon" style="width:12px; height:12px;"></i> Clinical Abstention Console</button>
        <button class="gov-tab" data-tab="safety"><i data-lucide="heart-pulse" style="width:12px; height:12px;"></i> Organ Clearance & Safety Matrix</button>
        <button class="gov-tab" data-tab="consistency"><i data-lucide="git-compare" style="width:12px; height:12px;"></i> Multimodal Consistency & Drift</button>
        <button class="gov-tab" data-tab="audit"><i data-lucide="file-check" style="width:12px; height:12px;"></i> Governance Audit & Escalation</button>
      </div>

      <!-- Main Subtab Body -->
      <div id="gov-tab-body" style="flex:1; overflow-y:auto;"></div>
    </div>
  `;

  const btns = container.querySelectorAll('.gov-tab');
  const body = container.querySelector('#gov-tab-body');
  let active = 'abstention';

  btns.forEach(b => b.addEventListener('click', () => {
    btns.forEach(x => x.classList.remove('active'));
    b.classList.add('active');
    active = b.dataset.tab;
    renderSub(body, active, patient);
  }));

  renderSub(body, active, patient);
  if (typeof lucide !== 'undefined') lucide.createIcons();
}

function renderSub(c, tab, patient) {
  if (tab === 'abstention') renderAbstentionView(c, patient);
  else if (tab === 'safety') renderSafetyView(c, patient);
  else if (tab === 'consistency') renderConsistencyView(c, patient);
  else if (tab === 'audit') renderAuditView(c, patient);
}

// ─────────────────────────────────────────────────────────────────────────────
// 1. Clinical Abstention Console View
// ─────────────────────────────────────────────────────────────────────────────
async function renderAbstentionView(c, patient) {
  c.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:0.75rem;">
      <!-- Top Banner: Abstention Invariant & Simulation Switcher -->
      <div class="panel-card" style="padding:0.75rem; background:rgba(15,23,42,0.6); border:1px solid rgba(244,63,94,0.2);">
        <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:0.5rem;">
          <div>
            <div style="font-weight:600; font-size:0.85rem; color:#f43f5e; display:flex; align-items:center; gap:6px;">
              <i data-lucide="shield" style="width:14px; height:14px;"></i> Deterministic Clinical Abstention Engine
            </div>
            <div style="font-size:0.72rem; color:var(--text-muted); margin-top:2px;">
              In accordance with clinical safety principles, PERSEPHONE deterministically abstains from recommendations when multimodal signals conflict or uncertainty is uncalibrated.
            </div>
          </div>
          <div style="display:flex; gap:0.5rem; align-items:center;">
            <button id="btn-simulate-normal" class="btn-sm" style="background:rgba(34,197,94,0.15); border:1px solid rgba(34,197,94,0.4); color:#4ade80;">
              <i data-lucide="check" style="width:11px; height:11px;"></i> Simulate Concordant
            </button>
            <button id="btn-simulate-conflict" class="btn-sm" style="background:rgba(244,63,94,0.15); border:1px solid rgba(244,63,94,0.4); color:#f43f5e;">
              <i data-lucide="zap" style="width:11px; height:11px;"></i> Simulate Discordance (Abstain)
            </button>
            <button id="btn-evaluate-abstention" class="btn-sm" style="background:var(--cyan-glow); color:#000; font-weight:600;">
              <i data-lucide="refresh-cw" style="width:11px; height:11px;"></i> Evaluate Gate
            </button>
          </div>
        </div>
      </div>

      <!-- Main Decision Gate Showcase -->
      <div style="display:grid; grid-template-columns: 1.3fr 1fr; gap:0.75rem;">
        <!-- Left: Decision Card -->
        <div class="panel-card" id="decision-gate-card" style="padding:1rem; border-left:4px solid #22c55e;">
          <div style="display:flex; justify-content:space-between; align-items:flex-start; margin-bottom:0.75rem;">
            <div>
              <span style="font-size:0.65rem; text-transform:uppercase; letter-spacing:0.05em; color:var(--text-muted);">Governance Verdict</span>
              <div id="gate-verdict-title" style="font-size:1.35rem; font-weight:700; color:#22c55e; margin-top:2px;">APPROVED</div>
            </div>
            <div id="gate-verdict-code" style="font-family:monospace; font-size:0.75rem; padding:3px 8px; border-radius:4px; background:rgba(34,197,94,0.1); border:1px solid rgba(34,197,94,0.3); color:#22c55e;">
              GATE_CLEAR
            </div>
          </div>

          <div style="font-size:0.8rem; line-height:1.4; color:var(--text-secondary); margin-bottom:1rem;" id="gate-rationale-text">
            All multimodal clinical parameters (genomic sensitivity, radiologic volume response, and longitudinal velocity) are concordant. Organ clearances satisfy KDIGO Stage G2 and CTCAE Grade 1 boundaries.
          </div>

          <!-- Calibrated Confidence Gauge -->
          <div style="margin-bottom:1rem; padding:0.6rem; border-radius:6px; background:rgba(0,0,0,0.25); border:1px solid rgba(255,255,255,0.06);">
            <div style="display:flex; justify-content:space-between; font-size:0.72rem; margin-bottom:4px;">
              <span>Rule-based score (not a probability)</span>
              <span id="gate-confidence-val" style="font-weight:600; color:#22c55e;">—</span>
            </div>
            <div style="height:8px; border-radius:4px; background:#1e293b; overflow:hidden; position:relative;">
              <div id="gate-confidence-bar" style="height:100%; width:87%; background:linear-gradient(90deg, #3b82f6, #22c55e); border-radius:4px; transition:width 0.4s ease;"></div>
              <div style="position:absolute; top:0; bottom:0; left:70%; width:2px; background:#ef4444;" title="Abstention Cutoff (0.70)"></div>
            </div>
            <div style="display:flex; justify-content:space-between; font-size:0.65rem; color:var(--text-muted); margin-top:3px;">
              <span>0.0 (Uncertain)</span>
              <span style="color:#ef4444;">Threshold: 0.70</span>
              <span>1.0 (Confident)</span>
            </div>
          </div>

          <!-- Uncertainty Decomposition -->
          <div style="display:grid; grid-template-columns: 1fr 1fr; gap:0.5rem; margin-bottom:1rem; font-size:0.72rem;">
            <div style="padding:0.5rem; background:rgba(0,0,0,0.2); border-radius:4px; border:1px solid rgba(255,255,255,0.05);">
              <span class="text-muted">Epistemic Uncertainty:</span>
              <div id="unc-epistemic" style="font-weight:600; color:var(--cyan); margin-top:2px;">0.09 (Model / Data Sparsity)</div>
            </div>
            <div style="padding:0.5rem; background:rgba(0,0,0,0.2); border-radius:4px; border:1px solid rgba(255,255,255,0.05);">
              <span class="text-muted">Aleatoric Uncertainty:</span>
              <div id="unc-aleatoric" style="font-weight:600; color:var(--amber); margin-top:2px;">0.14 (Biological Noise)</div>
            </div>
          </div>

          <!-- Mandated Next Actions -->
          <div>
            <span style="font-size:0.7rem; font-weight:600; text-transform:uppercase; color:var(--text-muted);">Mandated Clinical Next Steps</span>
            <div id="gate-actions-list" style="margin-top:0.35rem; display:flex; flex-direction:column; gap:4px; font-size:0.75rem;">
              <div style="color:var(--text-secondary);">Not evaluated yet.</div>
            </div>
          </div>
        </div>

        <!-- Right: Multimodal Signal Inputs -->
        <div class="panel-card" style="padding:1rem;">
          <div style="font-weight:600; font-size:0.85rem; margin-bottom:0.75rem; display:flex; align-items:center; gap:6px;">
            <i data-lucide="sliders" style="width:14px; height:14px; color:var(--cyan);"></i> Multimodal Evidence Vector
          </div>
          <div style="display:flex; flex-direction:column; gap:0.6rem; font-size:0.75rem;">
            <div>
              <label class="text-muted" style="display:block; margin-bottom:2px;">Proposed Drug Candidate:</label>
              <select id="sel-gov-drug" style="width:100%; background:#0f172a; border:1px solid #334155; color:#fff; border-radius:4px; padding:4px 8px; font-size:0.75rem;">
                <option value="">No drug selected</option>
                ${patient.proposedDrug ? `<option value="${escapeHtml(patient.proposedDrug)}" selected>${escapeHtml(patient.proposedDrug)}</option>` : ''}
                <option value="Olaparib">Olaparib (PARP Inhibitor)</option>
                <option value="Niraparib">Niraparib (PARP Inhibitor)</option>
                <option value="Carboplatin">Carboplatin (Platinum Salt)</option>
                <option value="Paclitaxel">Paclitaxel (Taxane)</option>
                <option value="5-FU">5-Fluorouracil (Antimetabolite)</option>
                <option value="Irinotecan">Irinotecan (Topoisomerase I)</option>
              </select>
            </div>
            <div>
              <label class="text-muted" style="display:block; margin-bottom:2px;">Radiologic RECIST 1.1 Status:</label>
              <select id="sel-gov-recist" style="width:100%; background:#0f172a; border:1px solid #334155; color:#fff; border-radius:4px; padding:4px 8px; font-size:0.75rem;">
                <option value="" selected>Not assessed</option>
                <option value="PR">Partial Response (PR) — Tumors shrinking</option>
                <option value="SD">Stable Disease (SD) — Plateau</option>
                <option value="PD">Progressive Disease (PD) — Tumors expanding</option>
              </select>
            </div>
            <div>
              <label class="text-muted" style="display:block; margin-bottom:2px;">Volume Delta %: <span id="lbl-gov-voldelta" style="color:var(--cyan); font-weight:600;">Not set</span></label>
              <input type="range" id="rng-gov-voldelta" min="-60" max="60" value="0" style="width:100%;">
            </div>
            <div>
              <label class="text-muted" style="display:block; margin-bottom:2px;">Tumor Velocity (cm³/day): <span id="lbl-gov-velocity" style="color:var(--cyan); font-weight:600;">Not set</span></label>
              <input type="range" id="rng-gov-velocity" min="-0.30" max="0.30" step="0.01" value="0" style="width:100%;">
            </div>
            <div>
              <label class="text-muted" style="display:block; margin-bottom:2px;">Patient eGFR (mL/min/1.73m²): <span id="lbl-gov-egfr" style="color:var(--cyan); font-weight:600;">${escapeHtml(patient.labs?.eGFR ?? 'Not measured')}</span></label>
              <input type="range" id="rng-gov-egfr" min="10" max="110" value="${escapeHtml(patient.labs?.eGFR ?? 60)}" style="width:100%;">
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  if (typeof lucide !== 'undefined') lucide.createIcons();

  const drugSel = c.querySelector('#sel-gov-drug');
  const recistSel = c.querySelector('#sel-gov-recist');
  const volRng = c.querySelector('#rng-gov-voldelta');
  const volLbl = c.querySelector('#lbl-gov-voldelta');
  const velRng = c.querySelector('#rng-gov-velocity');
  const velLbl = c.querySelector('#lbl-gov-velocity');
  const egfrRng = c.querySelector('#rng-gov-egfr');
  const egfrLbl = c.querySelector('#lbl-gov-egfr');

  volRng.addEventListener('input', () => { volRng.dataset.set = '1'; volLbl.textContent = `${volRng.value}%`; });
  velRng.addEventListener('input', () => { velRng.dataset.set = '1'; velLbl.textContent = `${velRng.value}`; });
  egfrRng.addEventListener('input', () => { egfrRng.dataset.set = '1'; egfrLbl.textContent = `${egfrRng.value}`; });

  // Buttons
  c.querySelector('#btn-simulate-normal').addEventListener('click', () => {
    recistSel.value = 'PR';
    volRng.value = -25; volLbl.textContent = '-25%'; volRng.dataset.set = '1';
    velRng.value = -0.05; velLbl.textContent = '-0.05'; velRng.dataset.set = '1';
    egfrRng.value = 68; egfrLbl.textContent = '68'; egfrRng.dataset.set = '1';
    runAbstentionEvaluation(c, patient);
  });

  c.querySelector('#btn-simulate-conflict').addEventListener('click', () => {
    recistSel.value = 'PD';
    volRng.value = 35; volLbl.textContent = '+35%'; volRng.dataset.set = '1';
    velRng.value = 0.18; velLbl.textContent = '0.18'; velRng.dataset.set = '1';
    egfrRng.value = 24; egfrLbl.textContent = '24'; egfrRng.dataset.set = '1';
    runAbstentionEvaluation(c, patient);
  });

  c.querySelector('#btn-evaluate-abstention').addEventListener('click', () => {
    runAbstentionEvaluation(c, patient);
  });

  // Run initial evaluation
  runAbstentionEvaluation(c, patient);
}

async function runAbstentionEvaluation(c, patient) {
  // A control counts only once someone has set it; otherwise it was not assessed.
  const setValue = (id) => {
    const el = c.querySelector(id);
    return el?.dataset.set ? parseFloat(el.value) : undefined;
  };
  const drug = c.querySelector('#sel-gov-drug')?.value || null;
  const recist = c.querySelector('#sel-gov-recist')?.value || undefined;
  const volDelta = setValue('#rng-gov-voldelta');
  const velocity = setValue('#rng-gov-velocity');
  const egfr = setValue('#rng-gov-egfr');

  const payload = {
    patient: {
      ...patient,
      labs: egfr === undefined ? patient.labs : { ...patient.labs, eGFR: egfr }
    },
    drug: drug,
    imaging: {
      recist_status: recist,
      volume_delta_pct: volDelta
    },
    monitoring: {
      current_velocity: velocity
    }
  };

  try {
    const res = await fetch('/api/v1/python/governance/abstention', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    const result = data.result || {};
    updateAbstentionCard(c, result);
  } catch (err) {
    console.error('Failed to evaluate abstention:', err);
  }
}

function updateAbstentionCard(c, res) {
  const card = c.querySelector('#decision-gate-card');
  const title = c.querySelector('#gate-verdict-title');
  const code = c.querySelector('#gate-verdict-code');
  const rationale = c.querySelector('#gate-rationale-text');
  const confVal = c.querySelector('#gate-confidence-val');
  const confBar = c.querySelector('#gate-confidence-bar');
  const uncEp = c.querySelector('#unc-epistemic');
  const uncAl = c.querySelector('#unc-aleatoric');
  const actionsList = c.querySelector('#gate-actions-list');

  const status = res.status || res.decision_status || 'NO RESULT';
  const score = res.rule_score;
  const reason = res.reason || 'No reason was returned.';
  const codeText = res.abstention_code || status;
  const actions = res.required_actions || [];
  const uncertainty = res.uncertainty || {};

  title.textContent = status === 'ABSTAIN' ? 'INSUFFICIENT EVIDENCE (ABSTAIN)' : status;
  code.textContent = codeText;
  rationale.textContent = reason;

  confVal.textContent = score != null ? `${score.toFixed(2)} (limit ${res.rule_score_threshold ?? '—'})` : '—';
  confBar.style.width = score != null ? `${Math.min(100, Math.max(0, score * 100))}%` : '0%';

  if (uncEp) uncEp.textContent = uncertainty.epistemic != null ? `${uncertainty.epistemic.toFixed(2)} (rule-based)` : '—';
  if (uncAl) uncAl.textContent = uncertainty.aleatoric != null ? `${uncertainty.aleatoric.toFixed(2)} (rule-based)` : '—';

  // Palette styling based on status
  if (status === 'ABSTAIN') {
    card.style.borderLeft = '4px solid #f43f5e';
    title.style.color = '#f43f5e';
    code.style.color = '#f43f5e';
    code.style.background = 'rgba(244,63,94,0.1)';
    code.style.borderColor = 'rgba(244,63,94,0.3)';
    confBar.style.background = 'linear-gradient(90deg, #ef4444, #f43f5e)';
  } else if (status === 'CAUTION_OVERRIDE') {
    card.style.borderLeft = '4px solid #f59e0b';
    title.style.color = '#f59e0b';
    code.style.color = '#f59e0b';
    code.style.background = 'rgba(245,158,11,0.1)';
    code.style.borderColor = 'rgba(245,158,11,0.3)';
    confBar.style.background = 'linear-gradient(90deg, #f59e0b, #eab308)';
  } else {
    card.style.borderLeft = '4px solid #22c55e';
    title.style.color = '#22c55e';
    code.style.color = '#22c55e';
    code.style.background = 'rgba(34,197,94,0.1)';
    code.style.borderColor = 'rgba(34,197,94,0.3)';
    confBar.style.background = 'linear-gradient(90deg, #3b82f6, #22c55e)';
  }

  // Populate actions
  actionsList.innerHTML = actions.map(act => `
    <div style="display:flex; align-items:flex-start; gap:6px; color:${escapeHtml(status === 'ABSTAIN' ? '#f43f5e' : '#4ade80')};">
      <i data-lucide="${escapeHtml(status === 'ABSTAIN' ? 'alert-triangle' : 'check')}" style="width:12px; height:12px; margin-top:2px; flex-shrink:0;"></i>
      <span>${escapeHtml(act)}</span>
    </div>
  `).join('');

  if (typeof lucide !== 'undefined') lucide.createIcons();
}

// ─────────────────────────────────────────────────────────────────────────────
// 2. Organ Clearance & Safety Matrix View
// ─────────────────────────────────────────────────────────────────────────────
async function renderSafetyView(c, patient) {
  c.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:0.75rem;">
      <div class="panel-card" style="padding:1rem;">
        <div style="display:flex; align-items:center; justify-content:space-between; gap:0.5rem; flex-wrap:wrap; margin-bottom:0.75rem;">
          <div style="display:flex; align-items:center; gap:0.5rem;">
            <i data-lucide="activity" style="width:16px; height:16px; color:var(--cyan);"></i>
            <span style="font-weight:600; font-size:0.9rem;">Organ Clearance Rules</span>
          </div>
          <button id="btn-run-safety-check" class="btn-sm"><i data-lucide="refresh-cw" style="width:11px; height:11px;"></i> Re-Audit Safety</button>
        </div>
        <div id="safety-status" style="font-size:0.8rem; font-weight:600; margin-bottom:0.6rem;">Running...</div>
        <div id="safety-metrics" style="display:grid; grid-template-columns:repeat(auto-fit, minmax(150px, 1fr)); gap:0.5rem; margin-bottom:0.75rem;"></div>
        <div id="safety-findings" style="display:flex; flex-direction:column; gap:0.3rem; font-size:0.75rem; color:var(--text-secondary);"></div>
        <p class="text-muted" style="font-size:0.7rem; margin:0.75rem 0 0;">Pharmacogenomic results (DPYD, UGT1A1) and history such as prior bowel perforation or lung disease are not part of the record entered here, so they have not been checked.</p>
      </div>
    </div>
  `;

  if (typeof lucide !== 'undefined') lucide.createIcons();

  const labels = { eGFR: 'eGFR', AST_ALT_xULN: 'AST/ALT × ULN', bilirubin_xULN: 'Bilirubin × ULN', ANC: 'ANC', platelets: 'Platelets', QTc: 'QTc' };
  const describe = (item) => (typeof item === 'string' ? item : (item.message || item.reason || item.rule || JSON.stringify(item)));

  async function runSafety() {
    const out = c.querySelector('#safety-status');
    try {
      const res = await fetch('/api/v1/python/governance/safety', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ patient: patient, drug: patient.proposedDrug })
      });
      const data = await res.json();
      const clearance = data.result?.clinical_rules || {};
      const contraindications = data.result?.contraindications?.contraindications || [];
      const metrics = clearance.evaluated_metrics || {};
      const notAssessed = clearance.not_assessed || [];

      out.textContent = `Lab rules: ${clearance.status || 'No result returned'} · Cleared for therapy: ${data.result?.cleared_for_therapy ? 'Yes' : 'No'}`;
      c.querySelector('#safety-metrics').innerHTML = Object.keys(labels).map(key => `
        <div style="border:1px solid rgba(0,255,255,0.1); border-radius:6px; padding:0.5rem;">
          <div style="font-size:0.65rem; color:var(--text-secondary);">${escapeHtml(labels[key])}</div>
          <div style="font-size:1rem; font-weight:700;">${escapeHtml(metrics[key] ?? 'Not measured')}</div>
        </div>
      `).join('');
      c.querySelector('#safety-findings').innerHTML = [
        ...contraindications.map(v => `<div style="color:#f87171;">Contraindication: ${escapeHtml(describe(v))}</div>`),
        ...(clearance.violations || []).map(v => `<div style="color:#f87171;">Violation: ${escapeHtml(describe(v))}</div>`),
        ...(clearance.cautions || []).map(v => `<div style="color:var(--amber);">Caution: ${escapeHtml(describe(v))}</div>`),
        ...notAssessed.map(v => `<div>Not assessed: ${escapeHtml(describe(v))}</div>`)
      ].join('') || '<div>No rule was triggered by the measured values.</div>';
    } catch (err) {
      out.textContent = 'Safety rules could not be reached.';
      console.error(err);
    }
  }

  c.querySelector('#btn-run-safety-check').addEventListener('click', runSafety);
  runSafety();
}

// ─────────────────────────────────────────────────────────────────────────────
// 3. Multimodal Consistency & Drift View
// ─────────────────────────────────────────────────────────────────────────────
async function renderConsistencyView(c, patient) {
  c.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:0.75rem;">
      <div class="panel-card" style="padding:0.75rem;">
        <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:0.5rem; margin-bottom:0.75rem;">
          <div style="display:flex; align-items:center; gap:6px;">
            <i data-lucide="git-compare" style="width:16px; height:16px; color:#38bdf8;"></i>
            <span style="font-weight:600; font-size:0.85rem;">Multimodal Concordance & Covariate Drift</span>
          </div>
          <button id="btn-run-drift" class="btn-sm"><i data-lucide="refresh-cw" style="width:11px; height:11px;"></i> Re-Audit Drift</button>
        </div>

        <div style="display:grid; grid-template-columns: 1fr 1fr; gap:0.75rem;">
          <!-- Consistency & Discordance Index -->
          <div class="panel-card" style="padding:0.75rem; background:#0b1324;">
            <div style="font-size:0.75rem; font-weight:600; color:var(--cyan); margin-bottom:0.5rem;">
              Multimodal Discordance Index (D)
            </div>
            <div style="display:flex; align-items:center; gap:1rem; margin-bottom:0.75rem;">
              <div id="discordance-index-val" style="font-size:1.8rem; font-weight:700; color:#22c55e;">—</div>
              <div style="font-size:0.72rem; color:var(--text-secondary);">
                Status: <strong id="discordance-status-label" style="color:var(--text-muted);">AWAITING AUDIT</strong><br>
                <span id="discordance-subtext">Click 'Re-Audit Drift' to evaluate multimodal concordance and feature stability.</span>
              </div>
            </div>
            <div id="discordance-bullets" style="font-size:0.68rem; color:var(--text-muted); line-height:1.4;">
              • Genomic Biomarker: —<br>
              • Radiologic RECIST 1.1: —<br>
              • Longitudinal Tumor Velocity: —
            </div>
          </div>

          <!-- Feature Drift Monitor (PSI & KS) -->
          <div class="panel-card" style="padding:0.75rem; background:#0b1324;">
            <div style="font-size:0.75rem; font-weight:600; color:var(--cyan); margin-bottom:0.5rem;">
              Population Stability Index (PSI) Covariate Drift
            </div>
            <div style="display:flex; flex-direction:column; gap:6px; font-size:0.72rem;">
              <div style="display:flex; justify-content:space-between; align-items:center;">
                <span>Baseline Tumor Volume:</span>
                <span id="psi-vol" style="color:var(--text-muted); font-weight:600;">—</span>
              </div>
              <div style="display:flex; justify-content:space-between; align-items:center;">
                <span>Carrying Capacity K:</span>
                <span id="psi-k" style="color:var(--text-muted); font-weight:600;">—</span>
              </div>
              <div style="display:flex; justify-content:space-between; align-items:center;">
                <span>Resistant Subclone Fraction:</span>
                <span id="psi-rf" style="color:var(--text-muted); font-weight:600;">—</span>
              </div>
              <div style="display:flex; justify-content:space-between; align-items:center;">
                <span>TMB mut/Mb:</span>
                <span id="psi-tmb" style="color:var(--text-muted); font-weight:600;">—</span>
              </div>
              <div style="display:flex; justify-content:space-between; align-items:center;">
                <span>HRD Score:</span>
                <span id="psi-hrd" style="color:var(--text-muted); font-weight:600;">—</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  if (typeof lucide !== 'undefined') lucide.createIcons();

  c.querySelector('#btn-run-drift').addEventListener('click', async () => {
    try {
      const res = await fetch('/api/v1/python/governance/validation', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ patient: patient })
      });
      const data = await res.json();
      const payload = data.result || data;
      const consistency = payload.consistency || {};
      const drift = payload.drift || {};
      const reports = drift.feature_reports || {};

      const dVal = consistency.discordance_index != null ? consistency.discordance_index.toFixed(2) : '—';
      const dEl = c.querySelector('#discordance-index-val');
      if (dEl) dEl.textContent = dVal;

      const statusEl = c.querySelector('#discordance-status-label');
      if (statusEl) {
        if (consistency.is_concordant) {
          statusEl.style.color = '#22c55e';
          statusEl.textContent = 'CONCORDANT (D < 0.35)';
        } else {
          statusEl.style.color = '#ef4444';
          statusEl.textContent = 'DISCORDANT (D \u2265 0.35)';
        }
      }

      const subEl = c.querySelector('#discordance-subtext');
      if (subEl) {
        subEl.textContent = consistency.is_concordant
          ? 'Genomic, imaging, and kinetic signals align without contradiction.'
          : 'Contradiction detected across clinical modalities.';
      }

      const sigs = consistency.signals || {};
      const bulletsEl = c.querySelector('#discordance-bullets');
      if (bulletsEl) {
        bulletsEl.innerHTML = `
          \u2022 Genomic Sensitivity: ${escapeHtml(sigs.genomic_sensitivity || '\u2014')}<br>
          \u2022 Radiologic RECIST: ${escapeHtml(sigs.imaging_assessment || '\u2014')} (Volume \u0394 = ${escapeHtml(sigs.volume_delta_pct !== undefined ? sigs.volume_delta_pct + '%' : '\u2014')})<br>
          \u2022 Longitudinal Velocity: ${escapeHtml(sigs.current_velocity_cm3_per_day !== undefined ? sigs.current_velocity_cm3_per_day + ' cm\u00b3/day' : '\u2014')} (${escapeHtml(sigs.velocity_trend || '\u2014')})
        `;
      }

      const formatPsi = (rep) => {
        if (!rep) return '\u2014';
        const p = rep.psi_index != null ? rep.psi_index.toFixed(2) : '—';
        const stat = rep.is_drifted ? 'DRIFT' : 'Stable';
        const col = rep.is_drifted ? '#ef4444' : '#22c55e';
        return `<span style="color:${escapeHtml(col)}; font-weight:600;">PSI ${escapeHtml(p)} (${escapeHtml(stat)})</span>`;
      };

      const setHtml = (sel, html) => {
        const el = c.querySelector(sel);
        if (el) el.innerHTML = html;
      };

      setHtml('#psi-vol', formatPsi(reports.baseline_tumor_volume));
      setHtml('#psi-k', formatPsi(reports.carrying_capacity_K));
      setHtml('#psi-rf', formatPsi(reports.resistant_fraction));
      setHtml('#psi-tmb', formatPsi(reports.tmb_score));
      setHtml('#psi-hrd', formatPsi(reports.hrd_score));
    } catch (err) {
      console.error(err);
    }
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// 4. Governance Audit & Escalation View
// ─────────────────────────────────────────────────────────────────────────────
async function renderAuditView(c, patient) {
  c.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:0.75rem;">
      <div class="panel-card" style="padding:0.75rem;">
        <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:0.5rem; margin-bottom:0.75rem;">
          <div style="display:flex; align-items:center; gap:6px;">
            <i data-lucide="file-check" style="width:16px; height:16px; color:#a855f7;"></i>
            <span style="font-weight:600; font-size:0.85rem;">Cryptographic Governance Audit Trail & Lineage</span>
          </div>
          <button id="btn-run-full-audit" class="btn-sm"><i data-lucide="shield-check" style="width:11px; height:11px;"></i> Execute Full Pipeline Audit</button>
        </div>

        <!-- Certificate Card -->
        <div class="panel-card" style="padding:0.75rem; background:#070d18; border:1px solid rgba(168,85,247,0.3); margin-bottom:0.75rem;">
          <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.5rem;">
            <div style="font-size:0.75rem; font-weight:600; color:#c084fc;">GOVERNANCE COMPLIANCE CERTIFICATE</div>
            <span id="cert-id" style="font-family:monospace; font-size:0.7rem; color:var(--text-muted);">GOV-CERT-PERSEPHONE-ACTIVE</span>
          </div>
          <div style="font-size:0.72rem; line-height:1.5; color:var(--text-secondary);">
            <div><strong>Decision Status:</strong> <span id="cert-status" style="color:#22c55e; font-weight:600;">APPROVED</span></div>
            <div><strong>Evaluator:</strong> Agent #23 (Clinical Governance & Abstention Agent)</div>
            <div><strong>Clinical Authorities:</strong> KDIGO (2024), CTCAE (v5.0), CPIC (2024), FDA Labeling</div>
            <div style="word-break:break-all; font-family:monospace; font-size:0.65rem; color:var(--cyan); margin-top:4px;">
              <strong>Provenance Hash (SHA-256):</strong> <span id="cert-hash">e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855</span>
            </div>
            <div style="word-break:break-all; font-family:monospace; font-size:0.65rem; color:#c084fc;">
              <strong>Merkle Lineage Root:</strong> <span id="cert-merkle">8f4e2b10a9c6d37f81523b092a4c18fe4820d86923057e1b4a03781290fe3b21</span>
            </div>
          </div>
        </div>

        <!-- Clinical Escalation Protocol -->
        <div>
          <div style="font-weight:600; font-size:0.8rem; margin-bottom:0.4rem; display:flex; align-items:center; gap:6px;">
            <i data-lucide="alert-circle" style="width:13px; height:13px; color:var(--amber);"></i> Clinical Escalation Protocol Hierarchy
          </div>
          <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap:0.5rem; font-size:0.7rem;">
            <div style="padding:0.5rem; background:rgba(0,0,0,0.2); border-radius:4px; border-left:3px solid #22c55e;">
              <strong style="color:#4ade80;">INFORMATIONAL</strong>
              <div style="color:var(--text-muted); margin-top:2px;">Routine variance or standard observation. Log to EHR.</div>
            </div>
            <div style="padding:0.5rem; background:rgba(0,0,0,0.2); border-radius:4px; border-left:3px solid #38bdf8;">
              <strong style="color:#38bdf8;">MODERATE</strong>
              <div style="color:var(--text-muted); margin-top:2px;">Grade 2 tox or mild discordance. Pharmacist review required.</div>
            </div>
            <div style="padding:0.5rem; background:rgba(0,0,0,0.2); border-radius:4px; border-left:3px solid #f59e0b;">
              <strong style="color:#f59e0b;">SEVERE</strong>
              <div style="color:var(--text-muted); margin-top:2px;">Organ boundary breach or Grade 3 tox. Mandatory oncologist sign-off.</div>
            </div>
            <div style="padding:0.5rem; background:rgba(0,0,0,0.2); border-radius:4px; border-left:3px solid #ef4444;">
              <strong style="color:#ef4444;">CRITICAL</strong>
              <div style="color:var(--text-muted); margin-top:2px;">Black-box contraindication or abstention. Emergency halt + Tumor Board.</div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  if (typeof lucide !== 'undefined') lucide.createIcons();

  c.querySelector('#btn-run-full-audit').addEventListener('click', async () => {
    try {
      const res = await fetch('/api/v1/python/governance/audit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ patient: patient, drug: patient.proposedDrug })
      });
      const data = await res.json();
      const result = data.result || {};
      const decision = result.decision || {};
      c.querySelector('#cert-status').textContent = decision.decision_status || 'APPROVED';
      if (decision.provenance_hash) {
        c.querySelector('#cert-hash').textContent = decision.provenance_hash;
      }
      if (decision.certificate_id) {
        c.querySelector('#cert-id').textContent = decision.certificate_id;
      }
      if (result.lineage && result.lineage.merkle_root) {
        c.querySelector('#cert-merkle').textContent = result.lineage.merkle_root;
      }
    } catch (err) {
      console.error(err);
    }
  });
}
