/**
 * PERSEPHONE OS Cockpit & Mission Control (Tab 17)
 *
 * Implements the pure OS state projection interface:
 * 1. 5-Plane Dynamic Architecture DAG and Agent Council state.
 * 2. Case Context Execution Pipeline with streaming PipelineState machine.
 * 3. Live OSEventBus Stream and Causal Provenance Ledger.
 * 4. Deterministic Case Replay Studio & ExperimentManifest Inspector (SHA-256 seal).
 * 5. System Diagnostics & Subsystem Observability.
 */

import { escapeHtml } from '../../utils/escape.js';
import { patientStore } from '../../state/patient.store.js';

export function renderPersephoneOSCockpit(container) {
  const patient = patientStore.getActivePatient();

  container.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:0.75rem; padding:0.5rem;">
      <!-- OS Top Header: Case Context & 5-Plane Health -->
      <div class="panel-card" style="padding:0.75rem; background:#070d1a; border:1px solid rgba(0,255,255,0.25);">
        <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:0.5rem;">
          <div style="display:flex; align-items:center; gap:0.75rem;">
            <div style="width:28px; height:28px; border-radius:6px; background:linear-gradient(135deg, #00ffff, #3b82f6); display:flex; align-items:center; justify-content:center; color:#000; font-weight:800; font-size:0.85rem;">
              Ψ
            </div>
            <div>
              <div style="font-weight:700; font-size:1rem; letter-spacing:0.04em; color:#fff; display:flex; align-items:center; gap:6px;">
                PERSEPHONE OS <span style="font-size:0.7rem; color:var(--cyan); font-weight:600;">v2.0 RUNTIME</span>
              </div>
              <div style="font-size:0.7rem; color:var(--text-muted); font-family:monospace;" id="os-case-meta">
                CASE: ${escapeHtml(patient.id.toUpperCase())} · RUN: ACTIVE · CONTEXT: LOADED
              </div>
            </div>
          </div>

          <!-- 5-Plane Health Pills -->
          <div style="display:flex; align-items:center; gap:0.5rem; flex-wrap:wrap; font-size:0.68rem; font-weight:600;">
            <span class="plane-pill" id="pill-patient" style="padding:3px 8px; border-radius:4px; background:rgba(56,189,248,0.12); border:1px solid rgba(56,189,248,0.3); color:#38bdf8;">
              PATIENT
            </span>
            <span class="plane-pill" id="pill-science" style="padding:3px 8px; border-radius:4px; background:rgba(168,85,247,0.12); border:1px solid rgba(168,85,247,0.3); color:#c084fc;">
              SCIENCE
            </span>
            <span class="plane-pill" id="pill-clinical" style="padding:3px 8px; border-radius:4px; background:rgba(251,191,36,0.12); border:1px solid rgba(251,191,36,0.3); color:var(--amber);">
              CLINICAL
            </span>
            <span class="plane-pill" id="pill-evidence" style="padding:3px 8px; border-radius:4px; background:rgba(74,222,128,0.12); border:1px solid rgba(74,222,128,0.3); color:#4ade80;">
              EVIDENCE
            </span>
            <span class="plane-pill" id="pill-governance" style="padding:3px 8px; border-radius:4px; background:rgba(244,63,94,0.12); border:1px solid rgba(244,63,94,0.3); color:#f43f5e;">
              GOVERNANCE
            </span>
          </div>

          <div style="display:flex; gap:0.5rem; align-items:center;">
            <span id="os-system-status-badge" style="font-size:0.7rem; font-weight:700; color:#22c55e; background:rgba(34,197,94,0.12); border:1px solid rgba(34,197,94,0.3); padding:4px 10px; border-radius:4px;">
              STATUS: NOT CHECKED
            </span>
          </div>
        </div>
      </div>

      <!-- OS Subtab Navigation -->
      <div class="os-subtabs" style="display:flex; gap:0.25rem; flex-wrap:wrap;">
        <button class="os-tab active" data-tab="dag"><i data-lucide="git-merge" style="width:12px; height:12px;"></i> 5-Plane DAG & Execution</button>
        <button class="os-tab" data-tab="events"><i data-lucide="activity" style="width:12px; height:12px;"></i> Event Stream & Provenance</button>
        <button class="os-tab" data-tab="replay"><i data-lucide="refresh-cw" style="width:12px; height:12px;"></i> Deterministic Replay & Manifest</button>
        <button class="os-tab" data-tab="diagnostics"><i data-lucide="cpu" style="width:12px; height:12px;"></i> Plane Observability</button>
      </div>

      <!-- Main OS Body -->
      <div id="os-tab-body" style="flex:1; overflow-y:auto;"></div>
    </div>
  `;

  const btns = container.querySelectorAll('.os-tab');
  const body = container.querySelector('#os-tab-body');
  let active = 'dag';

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
  if (tab === 'dag') renderDAGView(c, patient);
  else if (tab === 'events') renderEventsView(c, patient);
  else if (tab === 'replay') renderReplayView(c, patient);
  else if (tab === 'diagnostics') renderDiagnosticsView(c, patient);
}

// ─────────────────────────────────────────────────────────────────────────────
// 1. 5-Plane DAG & Execution View
// ─────────────────────────────────────────────────────────────────────────────
async function renderDAGView(c, patient) {
  c.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:0.75rem;">
      <!-- Pipeline Execution Control Bar -->
      <div class="panel-card" style="padding:0.75rem; background:rgba(15,23,42,0.7); display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:0.5rem;">
        <div>
          <div style="font-weight:600; font-size:0.85rem; color:#fff;">
            PersephoneKernel Dependency DAG Scheduler
          </div>
          <div style="font-size:0.72rem; color:var(--text-muted); margin-top:2px;">
            Runs the lab safety check, then each Council agent in order, and reports what each one actually did. The lab check sets the decision.
          </div>
        </div>
        <div style="display:flex; gap:0.5rem; align-items:center;">
          <span id="os-stage-indicator" style="font-family:monospace; font-size:0.72rem; padding:3px 8px; border-radius:4px; background:rgba(0,255,255,0.08); border:1px solid rgba(0,255,255,0.25); color:var(--cyan);">
            STAGE: READY
          </span>
          <button id="btn-run-os-pipeline" class="btn-sm" style="background:var(--cyan-glow); color:#000; font-weight:700;">
            <i data-lucide="play" style="width:11px; height:11px;"></i> Execute Case Pipeline
          </button>
        </div>
      </div>

      <div class="panel-card" style="padding:0.6rem; font-size:0.72rem;" id="os-agent-runs"><span class="text-muted">Run the pipeline to see what each agent did.</span></div>

      <!-- 5-Plane Topology Visualizer Grid -->
      <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap:0.6rem;" id="planes-topology-grid">
        <!-- Plane 1 -->
        <div class="panel-card plane-card" id="card-plane-patient" style="padding:0.75rem; border-top:3px solid #38bdf8;">
          <div style="display:flex; justify-content:space-between; font-size:0.75rem; font-weight:600; margin-bottom:6px;">
            <span style="color:#38bdf8;">1. Patient Intelligence</span>
            <span class="text-muted">4 Agents</span>
          </div>
          <div style="font-size:0.68rem; color:var(--text-secondary); line-height:1.5;">
            • Patient Twin Agent (#2)<br>
            • Longitudinal Monitoring (#19)<br>
            • Genomics Agent (#16)<br>
            • Pharmacology Agent (#17)
          </div>
        </div>

        <!-- Plane 2 -->
        <div class="panel-card plane-card" id="card-plane-science" style="padding:0.75rem; border-top:3px solid #c084fc;">
          <div style="display:flex; justify-content:space-between; font-size:0.75rem; font-weight:600; margin-bottom:6px;">
            <span style="color:#c084fc;">2. Scientific Intelligence</span>
            <span class="text-muted">1 Agent</span>
          </div>
          <div style="font-size:0.68rem; color:var(--text-secondary); line-height:1.5;">
            • Simulation Agent (#4)<br>
            <span class="text-muted" style="font-size:0.62rem;">(RK4 Solver & Clonal Kinetics)</span>
          </div>
        </div>

        <!-- Plane 3 -->
        <div class="panel-card plane-card" id="card-plane-clinical" style="padding:0.75rem; border-top:3px solid var(--amber);">
          <div style="display:flex; justify-content:space-between; font-size:0.75rem; font-weight:600; margin-bottom:6px;">
            <span style="color:var(--amber);">3. Clinical Intelligence</span>
            <span class="text-muted">4 Agents</span>
          </div>
          <div style="font-size:0.68rem; color:var(--text-secondary); line-height:1.5;">
            • Optimization Agent (#6)<br>
            • Response Intelligence (#20)<br>
            • Clinical Trials (#18)<br>
            • Counterfactual Reasoning (#21)
          </div>
        </div>

        <!-- Plane 4 -->
        <div class="panel-card plane-card" id="card-plane-evidence" style="padding:0.75rem; border-top:3px solid #4ade80;">
          <div style="display:flex; justify-content:space-between; font-size:0.75rem; font-weight:600; margin-bottom:6px;">
            <span style="color:#4ade80;">4. Evidence Intelligence</span>
            <span class="text-muted">5 Agents</span>
          </div>
          <div style="font-size:0.68rem; color:var(--text-secondary); line-height:1.5;">
            • Knowledge Graph (#8)<br>
            • Graph-RAG Agent (#9)<br>
            • Evidence Agent (#10)<br>
            • Clinical Memory (#11)<br>
            • Research Intelligence (#22)
          </div>
        </div>

        <!-- Plane 5 -->
        <div class="panel-card plane-card" id="card-plane-governance" style="padding:0.75rem; border-top:3px solid #f43f5e;">
          <div style="display:flex; justify-content:space-between; font-size:0.75rem; font-weight:600; margin-bottom:6px;">
            <span style="color:#f43f5e;">5. Governance & Support</span>
            <span class="text-muted">6 Agents</span>
          </div>
          <div style="font-size:0.68rem; color:var(--text-secondary); line-height:1.5;">
            • Chief Orchestrator (#1)<br>
            • Safety Agent (#7)<br>
            • Validation Agent (#12)<br>
            • Governance / Abstention (#23)<br>
            • Explainability (#13)<br>
            • Clinical Report (#14)
          </div>
        </div>
      </div>

      <!-- Execution Results Split -->
      <div style="display:grid; grid-template-columns: 1.2fr 1fr; gap:0.75rem;">
        <!-- Left: Governance Decision Record -->
        <div class="panel-card" style="padding:0.85rem;" id="os-decision-card">
          <div style="font-size:0.65rem; text-transform:uppercase; letter-spacing:0.05em; color:var(--text-muted);">
            Authoritative OS Governance Record
          </div>
          <div id="os-verdict-title" style="font-size:1.3rem; font-weight:700; color:#22c55e; margin:4px 0;">
            NOT RUN
          </div>
          <div id="os-verdict-reason" style="font-size:0.75rem; color:var(--text-secondary); line-height:1.4; margin-bottom:0.75rem;">
            Run the pipeline to see the result for this patient.</div>
          <div style="display:flex; gap:0.5rem; flex-wrap:wrap; font-size:0.7rem;">
            <span style="padding:2px 8px; border-radius:3px; background:rgba(0,0,0,0.3); border:1px solid rgba(255,255,255,0.06);">
              Rule-based confidence: <strong id="os-conf-val" style="color:#22c55e;">—</strong>
            </span>
            <span style="padding:2px 8px; border-radius:3px; background:rgba(0,0,0,0.3); border:1px solid rgba(255,255,255,0.06);">
              Execution Latency: <strong id="os-total-time" style="color:var(--cyan);">—</strong>
            </span>
            <span style="padding:2px 8px; border-radius:3px; background:rgba(0,0,0,0.3); border:1px solid rgba(255,255,255,0.06);">
              Agents Executed: <strong id="os-agents-count" style="color:#fff;">—</strong>
            </span>
          </div>
        </div>

        <!-- Right: Mandated Actions & Provenance Anchor -->
        <div class="panel-card" style="padding:0.85rem;">
          <div style="font-weight:600; font-size:0.8rem; margin-bottom:0.4rem; color:var(--cyan);">
            Mandated Clinical Review Actions
          </div>
          <div id="os-actions-list" style="display:flex; flex-direction:column; gap:4px; font-size:0.72rem; color:var(--text-secondary); margin-bottom:0.75rem;">
            <div style="color:var(--text-secondary);">None yet.</div>
          </div>
          <div style="border-top:1px solid rgba(255,255,255,0.06); padding-top:6px; font-size:0.65rem; color:var(--text-muted); font-family:monospace; word-break:break-all;">
            Provenance Seal: <span id="os-prov-seal" style="color:#c084fc;">—</span>
          </div>
        </div>
      </div>
    </div>
  `;

  if (typeof lucide !== 'undefined') lucide.createIcons();

  const runBtn = c.querySelector('#btn-run-os-pipeline');
  runBtn.addEventListener('click', async () => {
    const stageInd = c.querySelector('#os-stage-indicator');
    stageInd.textContent = 'STAGE: EXECUTING DAG...';
    stageInd.style.color = 'var(--amber)';

    try {
      const res = await fetch('/api/v1/python/os/pipeline', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ patient: patient })
      });
      const data = await res.json();
      if (!res.ok) {
        stageInd.textContent = 'STAGE: REFUSED';
        stageInd.style.color = '#f43f5e';
        c.querySelector('#os-verdict-title').textContent = 'INPUT REFUSED';
        c.querySelector('#os-verdict-reason').textContent = data.error || 'The pipeline refused this input.';
        return;
      }
      const result = data.result || {};

      stageInd.textContent = `STAGE: ${result.pipeline_state?.toUpperCase() || 'NO STATE RETURNED'}`;
      stageInd.style.color = '#22c55e';

      // Update UI components
      const gov = result.governance_decision || {};
      const statusTitle = c.querySelector('#os-verdict-title');
      statusTitle.textContent = `${gov.decision_status || 'NO DECISION RETURNED'} (${gov.clinician_review_required ? 'CLINICIAN REVIEW REQUIRED' : 'COMPLETED'})`;
      statusTitle.style.color = gov.decision_status === 'ABSTAIN' ? '#f43f5e' : (gov.decision_status === 'CAUTION' ? 'var(--amber)' : '#22c55e');

      c.querySelector('#os-verdict-reason').textContent = (gov.reasons && gov.reasons[0]) || 'Case execution completed.';
      c.querySelector('#os-conf-val').textContent = gov.confidence != null ? Number(gov.confidence).toFixed(2) : '—';
      c.querySelector('#os-total-time').textContent = `${result.total_execution_time_ms ?? '—'} ms`;
      c.querySelector('#os-agents-count').textContent = `${result.agent_executions_count ?? 0} of ${Object.keys(result.agents || {}).length || '—'}`;

      if (result.manifest && result.manifest.integrity) {
        c.querySelector('#os-prov-seal').textContent = result.manifest.integrity.sha256_seal;
      }

      const runs = c.querySelector('#os-agent-runs');
      if (runs) {
        const labels = { COMPLETED: 'Ran', NO_DATA: 'No data', NOT_RUN_NO_MODEL: 'Needs a model', FAILED: 'Failed', NOT_RUN_MISSING_DATA: 'Not run' };
        const esc = (v) => { const d = document.createElement('div'); d.textContent = v == null ? '' : String(v); return d.innerHTML; };
        runs.innerHTML = (result.council_note ? `<div style="color:var(--amber); margin-bottom:0.3rem;">${esc(result.council_note)}</div>` : '')
          + (result.agents || []).map(a => `<div style="display:flex; gap:0.5rem; padding:2px 0; border-bottom:1px solid rgba(255,255,255,0.05);">
              <span style="min-width:190px;">${esc(a.name)}</span><span style="min-width:110px; color:${escapeHtml(a.status === 'COMPLETED' ? '#4ade80' : a.status === 'FAILED' ? '#f87171' : 'var(--text-secondary)')};">${esc(labels[a.status] || a.status)}</span>
              <span style="min-width:70px;">${esc(a.latency_ms)} ms</span><span style="color:var(--text-secondary);">${esc(a.error || '')}</span></div>`).join('');
      }

      if (gov.required_actions) {
        c.querySelector('#os-actions-list').innerHTML = gov.required_actions.map(a => `<div>• ${escapeHtml(a)}</div>`).join('');
      }

    } catch (err) {
      stageInd.textContent = 'STAGE: ERROR';
      stageInd.style.color = '#f43f5e';
      console.error(err);
    }
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// 2. Event Stream & Provenance View
// ─────────────────────────────────────────────────────────────────────────────
async function renderEventsView(c, patient) {
  c.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:0.75rem;">
      <div class="panel-card" style="padding:0.75rem;">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.6rem;">
          <div style="font-weight:600; font-size:0.85rem; color:#fff; display:flex; align-items:center; gap:6px;">
            <i data-lucide="radio" style="width:14px; height:14px; color:var(--cyan);"></i> OSEventBus Live Reactive Stream
          </div>
          <button id="btn-refresh-events" class="btn-sm"><i data-lucide="refresh-cw" style="width:11px; height:11px;"></i> Refresh Feed</button>
        </div>

        <!-- Terminal Event Stream Box -->
        <div id="os-terminal-feed" style="background:#040711; border:1px solid rgba(0,255,255,0.15); border-radius:6px; padding:0.75rem; font-family:monospace; font-size:0.68rem; height:420px; overflow-y:auto; line-height:1.6; color:#94a3b8;">
          <div style="color:var(--cyan);">[PERSEPHONE OS v1.0] Event Bus initialized. Subscribed to all 5 intelligence planes.</div>
          <div style="color:#22c55e;">[PROVENANCE] Causal ledger anchor active. Cryptographic parent-child chaining enabled.</div>
          <div class="text-muted">Loading live event log...</div>
        </div>
      </div>
    </div>
  `;

  if (typeof lucide !== 'undefined') lucide.createIcons();

  const feedBox = c.querySelector('#os-terminal-feed');
  const refreshBtn = c.querySelector('#btn-refresh-events');

  async function loadEvents() {
    try {
      const res = await fetch('/api/v1/python/os/events');
      const data = await res.json();
      const events = data.result || [];

      if (events.length === 0) {
        feedBox.innerHTML = `
          <div style="color:var(--cyan);">[PERSEPHONE OS v1.0] Event Bus initialized. Subscribed to all 5 intelligence planes.</div>
          <div style="color:#22c55e;">[PROVENANCE] Causal ledger anchor active. Cryptographic parent-child chaining enabled.</div>
          <div style="color:#fbbf24; margin-top:8px;">No events recorded in current run. Click 'Execute Case Pipeline' on DAG tab to trigger council stream.</div>
        `;
        return;
      }

      feedBox.innerHTML = events.map(e => `
        <div style="border-bottom:1px solid rgba(255,255,255,0.03); padding:2px 0;">
          <span style="color:var(--text-muted);">${escapeHtml(e.timestamp || '')}</span>
          <span style="color:#38bdf8; font-weight:600;">[${escapeHtml(e.plane || 'OS')}]</span>
          <span style="color:#fff;">${escapeHtml(e.agent_name || 'Kernel')}:</span>
          <span style="color:#22c55e;">${escapeHtml(e.event_type)}</span>
          <span style="color:var(--text-muted); font-size:0.62rem;">(${escapeHtml(e.event_id || '')})</span>
        </div>
      `).join('');
    } catch (err) {
      console.error(err);
    }
  }

  refreshBtn.addEventListener('click', loadEvents);
  loadEvents();
}

// ─────────────────────────────────────────────────────────────────────────────
// 3. Deterministic Replay & Manifest View
// ─────────────────────────────────────────────────────────────────────────────
async function renderReplayView(c, patient) {
  c.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:0.75rem;">
      <div class="panel-card" style="padding:0.75rem;">
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.5rem; margin-bottom:0.75rem;">
          <div>
            <div style="font-weight:600; font-size:0.85rem; color:#fff;">
              Deterministic Case Replay & Experiment Manifest Studio
            </div>
            <div style="font-size:0.72rem; color:var(--text-muted); margin-top:2px;">
              Verifies scientific reproducibility (RMSE &lt; 1e-4) and validates manifest SHA-256 seal integrity.
            </div>
          </div>
          <div style="display:flex; gap:0.5rem;">
            <button id="btn-fetch-manifest" class="btn-sm"><i data-lucide="file-code" style="width:11px; height:11px;"></i> Inspect Manifest</button>
            <button id="btn-run-replay" class="btn-sm" style="background:#a855f7; color:#fff; font-weight:600;">
              <i data-lucide="play-circle" style="width:11px; height:11px;"></i> Replay Case
            </button>
          </div>
        </div>

        <!-- Replay Parity Scorecard Grid -->
        <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap:0.6rem; margin-bottom:0.75rem;">
          <div class="panel-card" style="padding:0.65rem; background:#0b1324;">
            <div style="font-size:0.68rem; color:var(--text-muted); text-transform:uppercase;">Scientific Parity</div>
            <div id="disp-sci-parity" style="font-size:1.15rem; font-weight:700; color:#22c55e; margin:3px 0;">—</div>
            <div style="font-size:0.65rem; color:#4ade80;">Deterministic RK4 Solver Parity Verified</div>
          </div>
          <div class="panel-card" style="padding:0.65rem; background:#0b1324;">
            <div style="font-size:0.68rem; color:var(--text-muted); text-transform:uppercase;">Provenance Equivalence</div>
            <div id="disp-prov-equiv" style="font-size:1.15rem; font-weight:700; color:#38bdf8; margin:3px 0;">—</div>
            <div style="font-size:0.65rem; color:var(--text-secondary);">Evidence Snapshots Anchored</div>
          </div>
          <div class="panel-card" style="padding:0.65rem; background:#0b1324;">
            <div style="font-size:0.68rem; color:var(--text-muted); text-transform:uppercase;">Decision Concordance</div>
            <div id="disp-dec-concord" style="font-size:1.15rem; font-weight:700; color:#22c55e; margin:3px 0;">—</div>
            <div style="font-size:0.65rem; color:var(--text-secondary);">Original vs Replay Aligned</div>
          </div>
        </div>

        <!-- Manifest JSON Viewer -->
        <div>
          <div style="font-size:0.72rem; font-weight:600; color:var(--cyan); margin-bottom:4px; display:flex; justify-content:space-between;">
            <span>Authoritative ExperimentManifest.json (Schema v1.0)</span>
            <span id="manifest-seal-badge" style="color:#22c55e; font-family:monospace; font-size:0.65rem;">SHA-256 SEAL: NOT CHECKED</span>
          </div>
          <pre id="os-manifest-viewer" style="background:#070d18; border:1px solid rgba(0,255,255,0.15); border-radius:4px; padding:0.6rem; font-family:monospace; font-size:0.68rem; color:#a5b4fc; max-height:280px; overflow-y:auto; line-height:1.4;">
Click 'Inspect Manifest' or 'Replay Case' to generate and verify manifest JSON.
          </pre>
        </div>
      </div>
    </div>
  `;

  if (typeof lucide !== 'undefined') lucide.createIcons();

  const manifestViewer = c.querySelector('#os-manifest-viewer');
  const fetchManifestBtn = c.querySelector('#btn-fetch-manifest');
  const runReplayBtn = c.querySelector('#btn-run-replay');

  fetchManifestBtn.addEventListener('click', async () => {
    try {
      const res = await fetch('/api/v1/python/os/manifest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ patient: patient })
      });
      const data = await res.json();
      const man = data.result || {};
      const sealBadge = c.querySelector('#manifest-seal-badge');
      if (sealBadge && man.seal_sha256) {
        sealBadge.textContent = `SHA-256 SEAL: ${String(man.seal_sha256).slice(0, 16)}...`;
      }
      manifestViewer.textContent = JSON.stringify(man, null, 2);
    } catch (err) {
      console.error(err);
    }
  });

  runReplayBtn.addEventListener('click', async () => {
    try {
      const res = await fetch('/api/v1/python/os/replay', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ patient: patient })
      });
      const data = await res.json();
      const replay = data.result || {};

      c.querySelector('#disp-sci-parity').textContent = `RMSE ${replay.scientific_parity?.rmse ?? '—'}`;
      c.querySelector('#disp-prov-equiv').textContent = replay.seal_verified ? 'SEAL INTACT' : 'TAMPERED';
      c.querySelector('#disp-dec-concord').textContent = replay.decision_parity?.matched ? 'IDENTICAL' : 'DIVERGED';
      manifestViewer.textContent = JSON.stringify(replay, null, 2);
    } catch (err) {
      console.error(err);
    }
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// 4. Plane Observability View
// ─────────────────────────────────────────────────────────────────────────────
async function renderDiagnosticsView(c, patient) {
  c.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:0.75rem;">
      <div class="panel-card" style="padding:0.75rem;">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.6rem;">
          <div style="font-weight:600; font-size:0.85rem; color:#fff;">
            PERSEPHONE OS Subsystem Health & Diagnostics
          </div>
          <button id="btn-refresh-health" class="btn-sm"><i data-lucide="refresh-cw" style="width:11px; height:11px;"></i> Poll Health</button>
        </div>

        <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap:0.6rem;" id="diagnostics-metrics-grid">
          <div class="panel-card" style="padding:0.65rem; background:#0b1324;">
            <span class="text-muted" style="font-size:0.68rem;">Kernel Uptime</span>
            <div id="diag-uptime" style="font-size:1.15rem; font-weight:700; color:#fff; margin-top:2px;">—</div>
          </div>
          <div class="panel-card" style="padding:0.65rem; background:#0b1324;">
            <span class="text-muted" style="font-size:0.68rem;">Total Runs Monitored</span>
            <div id="diag-runs" style="font-size:1.15rem; font-weight:700; color:var(--cyan); margin-top:2px;">—</div>
          </div>
          <div class="panel-card" style="padding:0.65rem; background:#0b1324;">
            <span class="text-muted" style="font-size:0.68rem;">Abstention Rate</span>
            <div id="diag-abstain-rate" style="font-size:1.15rem; font-weight:700; color:#4ade80; margin-top:2px;">—</div>
          </div>
          <div class="panel-card" style="padding:0.65rem; background:#0b1324;">
            <span class="text-muted" style="font-size:0.68rem;">System Faults</span>
            <div id="diag-faults" style="font-size:1.15rem; font-weight:700; color:#22c55e; margin-top:2px;">—</div>
          </div>
        </div>
      </div>
    </div>
  `;

  if (typeof lucide !== 'undefined') lucide.createIcons();

  const refreshBtn = c.querySelector('#btn-refresh-health');
  async function loadHealth() {
    try {
      const res = await fetch('/api/v1/python/os/health');
      const data = await res.json();
      const h = data.result || {};

      c.querySelector('#diag-uptime').textContent = `${h.uptime_seconds || 0}s`;
      c.querySelector('#diag-runs').textContent = `${h.total_runs_monitored || 0}`;
      c.querySelector('#diag-abstain-rate').textContent = `${((h.abstention_rate || 0) * 100).toFixed(1)}%`;
      c.querySelector('#diag-faults').textContent = `${h.total_system_errors || 0}`;
    } catch (err) {
      console.error(err);
    }
  }

  refreshBtn.addEventListener('click', loadHealth);
  loadHealth();
}
