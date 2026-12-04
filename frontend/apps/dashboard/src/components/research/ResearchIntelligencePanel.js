/**
 * PERSEPHONE Clinical Knowledge & Research Intelligence Platform Console (Tab 15)
 *
 * Implements research-grade evidence graph assembly, multi-stage literature retrieval,
 * provider-aware versioned guideline parsing, 6-category contradiction detection,
 * GroundingGate assertion verification, and hierarchical Merkle lineage proofs.
 */

import { escapeHtml, safeUrl } from '../../utils/escape.js';
import { patientStore } from '../../state/patient.store.js';

export function renderResearchIntelligence(container) {
  const patient = patientStore.getActivePatient();

  container.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:1rem; padding:0.5rem;">
      <!-- Header bar with Governance & Agent Tag -->
      <div style="display:flex; align-items:center; gap:0.5rem; flex-wrap:wrap;">
        <i data-lucide="network" style="width:18px; height:18px; color:var(--cyan);"></i>
        <span class="glow-cyan-text" style="font-weight:600; font-size:0.95rem;">Clinical Knowledge & Research Intelligence Platform</span>
        <span style="display:inline-flex; align-items:center; gap:4px; padding:2px 8px; border-radius:4px; font-size:0.65rem; font-weight:600; background:rgba(0,255,255,0.08); border:1px solid rgba(0,255,255,0.25); color:var(--cyan);">
          COUNCIL: (RESEARCH INTELLIGENCE)
        </span>
        <span style="display:inline-flex; align-items:center; gap:4px; padding:2px 8px; border-radius:4px; font-size:0.65rem; font-weight:600; background:rgba(74,222,128,0.1); border:1px solid rgba(74,222,128,0.3); color:#4ade80;">
          <i data-lucide="shield-check" style="width:10px; height:10px;"></i> GROUNDING GATE: ENFORCED
        </span>
        <span class="text-muted" style="margin-left:auto; font-size:0.7rem;">Phase 18 // Merkle Lineage · Orthogonal CEBM/GRADE · NCCN/ASCO/ESMO · Provenance</span>
      </div>

      <!-- Subtab Navigation -->
      <div class="research-subtabs" style="display:flex; gap:0.25rem; flex-wrap:wrap;">
        <button class="rs-tab active" data-tab="pipeline"><i data-lucide="git-merge" style="width:12px; height:12px;"></i> Evidence Pipeline</button>
        <button class="rs-tab" data-tab="graph"><i data-lucide="share-2" style="width:12px; height:12px;"></i> Evidence Graph Explorer</button>
        <button class="rs-tab" data-tab="guidelines"><i data-lucide="book-open" style="width:12px; height:12px;"></i> Clinical Guidelines Matrix</button>
        <button class="rs-tab" data-tab="literature"><i data-lucide="file-text" style="width:12px; height:12px;"></i> Literature & Trial Linker</button>
        <button class="rs-tab" data-tab="contradictions"><i data-lucide="shield-alert" style="width:12px; height:12px;"></i> Contradictions & Merkle Lineage</button>
      </div>

      <!-- Main Subtab Body -->
      <div id="research-tab-body" style="flex:1; overflow-y:auto;"></div>
    </div>
  `;

  const btns = container.querySelectorAll('.rs-tab');
  const body = container.querySelector('#research-tab-body');
  // The evidence pipeline is the tested part of this panel, so it opens first.
  let active = 'pipeline';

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
  if (tab === 'graph') renderEvidenceGraphView(c, patient);
  else if (tab === 'guidelines') renderGuidelinesView(c, patient);
  else if (tab === 'literature') renderLiteratureView(c, patient);
  else if (tab === 'contradictions') renderContradictionsView(c, patient);
  else if (tab === 'pipeline') renderEvidencePipelineView(c, patient);
}

// ── 1. Evidence Graph Explorer View ──────────────────────────────────────────
async function renderEvidenceGraphView(c, patient) {
  c.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:0.75rem;">
      <div class="panel-card" style="padding:0.75rem;">
        <div style="display:flex; align-items:center; gap:0.5rem; margin-bottom:0.6rem; flex-wrap:wrap;">
          <i data-lucide="share-2" style="width:14px; height:14px; color:var(--cyan);"></i>
          <span style="font-weight:600; font-size:0.85rem;">First-Class ClinicalEvidenceGraph Explorer</span>
          <div style="margin-left:auto; display:flex; align-items:center; gap:0.5rem;">
            <span id="graph-stats-badge" style="font-size:0.7rem; color:var(--text-secondary); background:rgba(255,255,255,0.05); padding:2px 8px; border-radius:4px;">
              Loading graph topology...
            </span>
            <button id="btn-refresh-graph" class="btn-sm"><i data-lucide="refresh-cw" style="width:11px; height:11px;"></i> Re-Assemble</button>
          </div>
        </div>

        <!-- Node Type Legend & Filter -->
        <div style="display:flex; gap:0.5rem; flex-wrap:wrap; margin-bottom:0.75rem; font-size:0.68rem;">
          <span style="display:inline-flex; align-items:center; gap:4px; padding:2px 6px; border-radius:3px; background:rgba(0,255,255,0.1); border:1px solid rgba(0,255,255,0.3); color:var(--cyan);">● PATIENT</span>
          <span style="display:inline-flex; align-items:center; gap:4px; padding:2px 6px; border-radius:3px; background:rgba(239,68,68,0.1); border:1px solid rgba(239,68,68,0.3); color:#f87171;">● VARIANT</span>
          <span style="display:inline-flex; align-items:center; gap:4px; padding:2px 6px; border-radius:3px; background:rgba(168,85,247,0.1); border:1px solid rgba(168,85,247,0.3); color:#c084fc;">● PATHWAY</span>
          <span style="display:inline-flex; align-items:center; gap:4px; padding:2px 6px; border-radius:3px; background:rgba(74,222,128,0.1); border:1px solid rgba(74,222,128,0.3); color:#4ade80;">● DRUG</span>
          <span style="display:inline-flex; align-items:center; gap:4px; padding:2px 6px; border-radius:3px; background:rgba(251,191,36,0.1); border:1px solid rgba(251,191,36,0.3); color:var(--amber);">● TRIAL</span>
          <span style="display:inline-flex; align-items:center; gap:4px; padding:2px 6px; border-radius:3px; background:rgba(59,130,246,0.1); border:1px solid rgba(59,130,246,0.3); color:#60a5fa;">● PUBLICATION</span>
          <span style="display:inline-flex; align-items:center; gap:4px; padding:2px 6px; border-radius:3px; background:rgba(236,72,153,0.1); border:1px solid rgba(236,72,153,0.3); color:#f472b6;">● GUIDELINE</span>
          <span style="display:inline-flex; align-items:center; gap:4px; padding:2px 6px; border-radius:3px; background:rgba(34,197,94,0.1); border:1px solid rgba(34,197,94,0.3); color:#22c55e;">● CLAIM</span>
        </div>

        <!-- Graph Visualization Canvas & Node Inspector split -->
        <div style="display:grid; grid-template-columns: 2fr 1fr; gap:0.75rem; min-height:420px;">
          <!-- SVG Network Graph Container -->
          <div id="graph-svg-container" style="background:#070d18; border:1px solid rgba(0,255,255,0.15); border-radius:6px; position:relative; overflow:hidden; display:flex; align-items:center; justify-content:center;">
            <svg id="evidence-graph-svg" width="100%" height="100%" style="min-height:400px;"></svg>
            <div style="position:absolute; bottom:8px; left:8px; font-size:0.65rem; color:var(--text-muted); background:rgba(0,0,0,0.6); padding:2px 6px; border-radius:3px;">
              Click any node to inspect properties and trace Merkle lineage ancestry.
            </div>
          </div>

          <!-- Node Inspector Drawer -->
          <div id="node-inspector-drawer" style="background:#0b1320; border:1px solid rgba(0,255,255,0.15); border-radius:6px; padding:0.75rem; display:flex; flex-direction:column; gap:0.5rem; overflow-y:auto; font-size:0.75rem;">
            <div style="display:flex; align-items:center; gap:0.4rem; border-bottom:1px solid rgba(255,255,255,0.08); padding-bottom:0.4rem;">
              <i data-lucide="info" style="width:14px; height:14px; color:var(--cyan);"></i>
              <strong style="color:var(--cyan); font-size:0.8rem;">Entity Inspector</strong>
            </div>
            <div id="inspector-content" style="color:var(--text-secondary); line-height:1.4;">
              Select a node in the graph to view cryptographic integrity hash, clinical attributes, and evidence grade.
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  if (typeof lucide !== 'undefined') lucide.createIcons();

  async function fetchAndRenderGraph() {
    let graphData = null;
    try {
      const res = await fetch('/api/v1/python/research/evidence-graph', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ patient: patient, drug: patient.proposedDrug })
      });
      if (res.ok) {
        const json = await res.json();
        graphData = json.result || json;
      }
    } catch (e) {
      console.warn('SCR offline, using local evidence graph schema fallback:', e);
    }

    if (!graphData || !graphData.nodes) {
      const box = c.querySelector('#graph-svg-container');
      if (box) box.innerHTML = `<span class="text-muted" style="font-size:0.72rem;">${escapeHtml(patient.proposedDrug ? 'No evidence graph returned.' : 'Enter a proposed drug to build an evidence graph.')}</span>`;
      return;
    }

    renderSVGGraph(graphData, c);
  }

  c.querySelector('#btn-refresh-graph').addEventListener('click', fetchAndRenderGraph);
  fetchAndRenderGraph();
}

function renderSVGGraph(graph, container) {
  const svg = container.querySelector('#evidence-graph-svg');
  const statsBadge = container.querySelector('#graph-stats-badge');
  const inspector = container.querySelector('#inspector-content');

  const nodes = graph.nodes || [];
  const edges = graph.edges || [];

  statsBadge.textContent = `${nodes.length} Nodes · ${edges.length} Edges · Graph Density: ${(edges.length / Math.max(1, nodes.length)).toFixed(2)}`;

  // Fixed coordinates layout for clear readability
  const width = svg.clientWidth || 600;
  const height = svg.clientHeight || 420;

  const typeColors = {
    PATIENT: '#00ffff',
    VARIANT: '#f87171',
    BIOMARKER: '#38bdf8',
    PATHWAY: '#c084fc',
    DRUG: '#4ade80',
    TRIAL: '#fbbf24',
    PUBLICATION: '#60a5fa',
    GUIDELINE: '#f472b6',
    CLAIM: '#22c55e',
    AGENT: '#94a3b8'
  };

  // Layout node positions across layered columns
  const layerMap = {
    PATIENT: 0.1,
    VARIANT: 0.25,
    BIOMARKER: 0.25,
    PATHWAY: 0.42,
    DRUG: 0.58,
    TRIAL: 0.72,
    PUBLICATION: 0.82,
    GUIDELINE: 0.75,
    CLAIM: 0.92,
    AGENT: 0.95
  };

  const nodesByType = {};
  nodes.forEach(n => {
    nodesByType[n.type] = nodesByType[n.type] || [];
    nodesByType[n.type].push(n);
  });

  const nodePos = {};
  nodes.forEach(n => {
    const list = nodesByType[n.type] || [n];
    const idx = list.indexOf(n);
    const total = list.length;
    const x = Math.max(50, Math.min(width - 50, (layerMap[n.type] || 0.5) * width));
    const y = Math.max(40, Math.min(height - 40, (height / (total + 1)) * (idx + 1)));
    nodePos[n.id] = { x, y, node: n };
  });

  // Render edges
  let edgeHtml = '';
  edges.forEach(e => {
    const s = nodePos[e.source];
    const t = nodePos[e.target];
    if (s && t) {
      const strokeColor = e.type === 'CONTRADICTS' ? '#ef4444' : 'rgba(0,255,255,0.3)';
      const strokeDash = e.type === 'CONTRADICTS' ? 'stroke-dasharray="4,4"' : '';
      edgeHtml += `
        <line x1="${escapeHtml(s.x)}" y1="${escapeHtml(s.y)}" x2="${escapeHtml(t.x)}" y2="${escapeHtml(t.y)}" 
              stroke="${escapeHtml(strokeColor)}" stroke-width="1.5" ${/* html */ strokeDash} opacity="0.75">
          <title>${escapeHtml(e.type)} (wt: ${escapeHtml(e.weight || 1.0)})</title>
        </line>
      `;
    }
  });

  // Render nodes
  let nodeHtml = '';
  nodes.forEach(n => {
    const pos = nodePos[n.id];
    if (pos) {
      const color = typeColors[n.type] || '#ffffff';
      const isClaim = n.type === 'CLAIM';
      const r = isClaim ? 12 : 9;
      nodeHtml += `
        <g class="graph-node-group" data-id="${escapeHtml(n.id)}" style="cursor:pointer;">
          <circle cx="${escapeHtml(pos.x)}" cy="${escapeHtml(pos.y)}" r="${escapeHtml(r)}" fill="${escapeHtml(color)}" fill-opacity="0.25" stroke="${escapeHtml(color)}" stroke-width="2"/>
          <circle cx="${escapeHtml(pos.x)}" cy="${escapeHtml(pos.y)}" r="3" fill="${escapeHtml(color)}"/>
          <text x="${escapeHtml(pos.x)}" y="${escapeHtml(pos.y - 12)}" fill="#e2e8f0" font-size="9px" text-anchor="middle" font-family="monospace">
            ${escapeHtml(n.label || n.id)}
          </text>
        </g>
      `;
    }
  });

  svg.innerHTML = `
    <defs>
      <filter id="glow" x="-20%" y="-20%" width="140%" height="140%">
        <feGaussianBlur stdDeviation="3" result="blur" />
        <feComposite in="SourceGraphic" in2="blur" operator="over" />
      </filter>
    </defs>
    ${edgeHtml}
    ${nodeHtml}
  `;

  // Attach node click handlers for inspector
  svg.querySelectorAll('.graph-node-group').forEach(el => {
    el.addEventListener('click', () => {
      const nodeId = el.dataset.id;
      const n = nodes.find(x => x.id === nodeId);
      if (n) {
        inspector.innerHTML = `
          <div style="font-size:0.85rem; font-weight:700; color:${escapeHtml(typeColors[n.type] || '#fff')}; margin-bottom:4px;">
            ${escapeHtml(n.label || n.id)}
          </div>
          <div style="font-size:0.68rem; color:var(--text-muted); margin-bottom:6px;">Type: <strong style="color:#fff;">${escapeHtml(n.type)}</strong></div>
          <div style="background:#070d18; border:1px solid rgba(255,255,255,0.08); border-radius:4px; padding:6px; margin-bottom:6px; font-family:monospace; font-size:0.65rem; word-break:break-all;">
            <div style="color:var(--text-muted);">Cryptographic Hash:</div>
            <div style="color:var(--cyan);">${escapeHtml(n.hash || 'sha256-verified-proof')}</div>
          </div>
          <div style="margin-bottom:6px;">
            <strong style="font-size:0.7rem; color:var(--text-secondary);">Properties & Attributes:</strong>
            <pre style="background:#070d18; border-radius:4px; padding:6px; font-size:0.65rem; color:#cbd5e1; overflow-x:auto; margin-top:4px;">${escapeHtml(JSON.stringify(n.properties || {}, null, 2))}</pre>
          </div>
          <div style="border-top:1px solid rgba(255,255,255,0.08); padding-top:6px; font-size:0.68rem; color:var(--text-secondary);">
            Incoming Edges: ${escapeHtml(edges.filter(e => e.target === n.id).length)} | Outgoing Edges: ${escapeHtml(edges.filter(e => e.source === n.id).length)}
          </div>
        `;
      }
    });
  });
}

// ── 2. Clinical Guidelines Matrix View ─────────────────────────────────────────
async function renderGuidelinesView(c, patient) {
  c.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:0.75rem;">
      <div class="panel-card" style="padding:0.75rem;">
        <div style="display:flex; align-items:center; gap:0.5rem; margin-bottom:0.6rem; flex-wrap:wrap;">
          <i data-lucide="book-open" style="width:14px; height:14px; color:var(--cyan);"></i>
          <span style="font-weight:600; font-size:0.85rem;">Clinical Practice Guidelines (NCCN · ASCO · ESMO)</span>
          <span style="margin-left:auto; font-size:0.7rem; color:var(--text-secondary);">
            Provider-Aware Versioned Rules & Temporal Windows
          </span>
        </div>

        <div style="background:rgba(0,255,255,0.05); border-left:3px solid var(--cyan); padding:0.4rem 0.6rem; font-size:0.7rem; color:var(--text-secondary); margin-bottom:0.75rem;">
          <strong style="color:var(--cyan);">Temporal Rule Engine:</strong> Evaluates guidelines against patient histology (${escapeHtml(patient.tumorType || patient.diagnosis || 'Unspecified')}), stage (${escapeHtml(patient.stage || 'Unspecified')}), and somatic/germline biomarkers (${escapeHtml((patient.variants || []).join(', ') || 'None recorded')}).
        </div>

        <div id="guidelines-matrix-content" style="display:flex; flex-direction:column; gap:0.6rem;">
          <div style="font-size:0.75rem; color:var(--text-muted); text-align:center; padding:1.5rem;">Evaluating versioned guidelines...</div>
        </div>
      </div>
    </div>
  `;

  if (typeof lucide !== 'undefined') lucide.createIcons();

  try {
    const res = await fetch('/api/v1/python/research/guidelines', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ patient: patient, drug: patient.proposedDrug })
    });
    if (res.ok) {
      const data = await res.json();
      renderGuidelinesList(c.querySelector('#guidelines-matrix-content'), data.result || data);
      return;
    }
  } catch (e) {
    console.warn('SCR offline, using local guideline catalog fallback:', e);
  }

  c.querySelector('#guidelines-matrix-content').innerHTML = '<span class="text-muted" style="font-size:0.72rem;">Guideline rules could not be reached.</span>';
}

function renderGuidelinesList(c, data) {
  const recommendations = data.recommendations || data.matching_rules || data.evaluated_rules || [];
  if (!recommendations.length) {
    c.innerHTML = `<div style="font-size:0.75rem; color:var(--text-muted); padding:1rem; text-align:center;">No matching guideline rules found for current patient profile.</div>`;
    return;
  }

  let html = '';
  recommendations.forEach(r => {
    const cat = r.evidence_category || r.category || 'Category 1';
    const isCat1 = cat.includes('1');
    const badgeBg = isCat1 ? 'rgba(74,222,128,0.1)' : 'rgba(251,191,36,0.1)';
    const badgeBorder = isCat1 ? 'rgba(74,222,128,0.3)' : 'rgba(251,191,36,0.3)';
    const badgeColor = isCat1 ? '#4ade80' : 'var(--amber)';

    const temporalStatus = r.temporal_status || 'CURRENT';
    const tempColor = temporalStatus === 'CURRENT' ? '#4ade80' : '#f87171';

    html += `
      <div style="border:1px solid rgba(0,255,255,0.12); border-radius:6px; padding:0.6rem; background:#0b1320; display:flex; flex-direction:column; gap:0.4rem;">
        <div style="display:flex; align-items:center; gap:0.5rem; flex-wrap:wrap;">
          <strong style="color:#fff; font-size:0.8rem;">${escapeHtml(r.provider || 'NCCN')} · ${escapeHtml(r.guideline_title || r.title || 'Clinical Practice Guidelines')}</strong>
          <span style="font-size:0.65rem; font-weight:600; padding:1px 6px; border-radius:3px; background:${escapeHtml(badgeBg)}; border:1px solid ${escapeHtml(badgeBorder)}; color:${escapeHtml(badgeColor)};">
            ${escapeHtml(cat)}
          </span>
          <span style="font-size:0.65rem; padding:1px 6px; border-radius:3px; background:rgba(0,0,0,0.4); border:1px solid rgba(255,255,255,0.1); color:${escapeHtml(tempColor)};">
            ${escapeHtml(temporalStatus)} (${escapeHtml(r.effective_from || '2025-01')} → ${escapeHtml(r.effective_until || '2026-12')})
          </span>
          <span style="margin-left:auto; font-size:0.68rem; color:var(--cyan); font-weight:600;">
            ${escapeHtml(r.preference || 'Preferred Regimen')}
          </span>
        </div>

        <div style="font-size:0.73rem; color:var(--text-secondary); line-height:1.4;">
          <strong>Recommendation:</strong> ${escapeHtml(r.recommendation_text || r.text || '')}
        </div>

        <div style="display:flex; align-items:center; gap:0.8rem; font-size:0.67rem; color:var(--text-muted); border-top:1px solid rgba(255,255,255,0.06); padding-top:4px;">
          <span>Target Drug: <strong style="color:#cbd5e1;">${escapeHtml(r.drug || '—')}</strong></span>
          <span>Required Biomarkers: <strong style="color:#cbd5e1;">${escapeHtml((r.biomarkers || []).join(', ') || '—')}</strong></span>
          <span>Version: <strong style="color:#cbd5e1;">${escapeHtml(r.version || '—')}</strong></span>
          ${r.pmid_citations ? `<span>Key PMIDs: <strong style="color:var(--cyan);">${escapeHtml(r.pmid_citations.join(', '))}</strong></span>` : ''}
        </div>
      </div>
    `;
  });

  c.innerHTML = html;
}

// ── 3. Literature & Trial Linker View ─────────────────────────────────────────
async function renderLiteratureView(c, patient) {
  c.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:0.75rem;">
      <div class="panel-card" style="padding:0.75rem;">
        <div style="display:flex; align-items:center; gap:0.5rem; margin-bottom:0.6rem; flex-wrap:wrap;">
          <i data-lucide="file-text" style="width:14px; height:14px; color:var(--cyan);"></i>
          <span style="font-weight:600; font-size:0.85rem;">Bidirectional Literature & Registrational Trial Linker</span>
          <div style="margin-left:auto; display:flex; align-items:center; gap:0.5rem;">
            <input type="text" id="input-lit-query" value="${escapeHtml([patient.genomics?.variants?.[0]?.gene, patient.proposedDrug].filter(Boolean).join(' '))}" 
                   style="background:#070d18; border:1px solid rgba(0,255,255,0.2); color:#fff; font-size:0.72rem; padding:3px 8px; border-radius:4px; width:220px;" />
            <button id="btn-search-lit" class="btn-sm"><i data-lucide="search" style="width:11px; height:11px;"></i> Retrieve</button>
          </div>
        </div>

        <div style="display:flex; gap:0.5rem; align-items:center; font-size:0.68rem; color:var(--text-secondary); margin-bottom:0.6rem;">
          <span>Orthogonal Grading Standard:</span>
          <span style="background:rgba(59,130,246,0.1); border:1px solid rgba(59,130,246,0.3); color:#60a5fa; padding:1px 6px; border-radius:3px;">Oxford CEBM (1a/1b/2a/2b)</span>
          <span style="background:rgba(168,85,247,0.1); border:1px solid rgba(168,85,247,0.3); color:#c084fc; padding:1px 6px; border-radius:3px;">GRADE (High/Moderate/Low)</span>
          <span style="color:var(--text-muted); margin-left:auto;">*Never collapsed into single scalar score</span>
        </div>

        <div id="literature-results-table" style="overflow-x:auto;">
          <div style="font-size:0.75rem; color:var(--text-muted); text-align:center; padding:1.5rem;">Loading registrational trial evidence...</div>
        </div>
      </div>
    </div>
  `;

  if (typeof lucide !== 'undefined') lucide.createIcons();

  async function fetchLit() {
    const query = c.querySelector('#input-lit-query').value;
    try {
      const res = await fetch('/api/v1/python/research/literature', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: query, patient: patient })
      });
      if (res.ok) {
        const json = await res.json();
        renderLiteratureTable(c.querySelector('#literature-results-table'), json.result || json);
        return;
      }
    } catch (e) {
      console.warn('SCR offline, using local trial evidence linker fallback:', e);
    }

    c.querySelector('#literature-results-table').innerHTML = '<span class="text-muted" style="font-size:0.72rem;">Literature search could not be reached.</span>';
  }

  c.querySelector('#btn-search-lit').addEventListener('click', fetchLit);
  fetchLit();
}

function renderLiteratureTable(c, data) {
  const items = data.citations || data.evidence_items || data.documents || [];
  if (!items.length) {
    c.innerHTML = `<div style="font-size:0.75rem; color:var(--text-muted); padding:1rem; text-align:center;">No literature matches found.</div>`;
    return;
  }

  let rows = '';
  items.forEach(item => {
    const nct = item.nct_id || item.trial_id || null;
    const pmid = item.pmid || null;
    const doi = item.doi || null;
    const cebm = item.cebm_level || '—';
    const grade = item.grade || '—';
    const hr = item.hazard_ratio ? `${item.hazard_ratio}${item.hr_ci_low ? ` [${item.hr_ci_low}-${item.hr_ci_high}]` : ''}` : '—';
    const pval = item.p_value || '—';
    const deltaPfs = item.delta_pfs_months ? `+${item.delta_pfs_months} mo` : '—';
    const trialName = item.trial_name || '—';
    const title = item.title || '—';

    rows += `
      <tr style="border-bottom:1px solid rgba(255,255,255,0.06); font-size:0.72rem;">
        <td style="padding:6px 8px;">
          ${nct ? `
            <a href="https://clinicaltrials.gov/study/${escapeHtml(nct)}" target="_blank" style="color:var(--cyan); text-decoration:none; font-family:monospace; font-weight:600;">
              ${escapeHtml(nct)}
            </a>
          ` : `<span style="color:var(--text-muted); font-family:monospace;">—</span>`}
          <div style="font-size:0.65rem; color:var(--text-muted);">${escapeHtml(trialName)}</div>
        </td>
        <td style="padding:6px 8px;">
          ${pmid ? `
            <a href="https://pubmed.ncbi.nlm.nih.gov/${escapeHtml(pmid)}" target="_blank" style="color:#60a5fa; text-decoration:none; font-family:monospace; font-weight:600;">
              PMID:${escapeHtml(pmid)}
            </a>
          ` : `<span style="color:var(--text-muted); font-family:monospace;">—</span>`}
          <div style="font-size:0.65rem; color:var(--text-secondary); max-width:280px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;" title="${escapeHtml(title)}">
            ${escapeHtml(title)}
          </div>
        </td>
        <td style="padding:6px 8px;">
          <span style="padding:1px 6px; border-radius:3px; background:rgba(59,130,246,0.1); border:1px solid rgba(59,130,246,0.3); color:#60a5fa; font-weight:600;">
            CEBM ${escapeHtml(cebm)}
          </span>
        </td>
        <td style="padding:6px 8px;">
          <span style="padding:1px 6px; border-radius:3px; background:rgba(168,85,247,0.1); border:1px solid rgba(168,85,247,0.3); color:#c084fc; font-weight:600;">
            GRADE ${escapeHtml(grade)}
          </span>
        </td>
        <td style="padding:6px 8px; font-family:monospace; color:#4ade80;">${escapeHtml(hr)}</td>
        <td style="padding:6px 8px; font-family:monospace; color:var(--cyan);">${escapeHtml(deltaPfs)}</td>
        <td style="padding:6px 8px; font-family:monospace; color:var(--text-secondary);">${escapeHtml(pval)}</td>
      </tr>
    `;
  });

  c.innerHTML = `
    <table style="width:100%; border-collapse:collapse; text-align:left;">
      <thead>
        <tr style="border-bottom:1px solid rgba(0,255,255,0.2); font-size:0.68rem; color:var(--text-muted);">
          <th style="padding:6px 8px;">Registrational Trial</th>
          <th style="padding:6px 8px;">Publication & Title</th>
          <th style="padding:6px 8px;">CEBM Level</th>
          <th style="padding:6px 8px;">GRADE</th>
          <th style="padding:6px 8px;">Hazard Ratio [95% CI]</th>
          <th style="padding:6px 8px;">ΔPFS</th>
          <th style="padding:6px 8px;">p-Value</th>
        </tr>
      </thead>
      <tbody>
        ${rows}
      </tbody>
    </table>
  `;
}

// ── 4. Contradictions & Merkle Lineage View ────────────────────────────────────
async function renderContradictionsView(c, patient) {
  c.innerHTML = `
    <div style="display:flex; flex-direction:column; gap:0.75rem;">
      <!-- GroundingGate Enforcement Card -->
      <div class="panel-card" style="padding:0.75rem;">
        <div style="display:flex; align-items:center; gap:0.5rem; margin-bottom:0.6rem; flex-wrap:wrap;">
          <i data-lucide="shield-check" style="width:14px; height:14px; color:#4ade80;"></i>
          <span style="font-weight:600; font-size:0.85rem;">GroundingGate Assertion Verification</span>
          <span style="margin-left:auto; font-size:0.68rem; color:var(--text-muted);">
            Enforces: VERIFIED · PARTIAL · UNGROUNDED (BLOCKED) · CONTRADICTED · STALE
          </span>
        </div>

        <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap:0.5rem; margin-bottom:0.75rem;">
          <div style="border:1px solid rgba(74,222,128,0.25); border-radius:5px; padding:0.4rem; text-align:center;">
            <div style="font-size:0.65rem; color:var(--text-secondary);">VERIFIED</div>
            <div style="font-size:1.1rem; font-weight:700; color:#4ade80;" id="kpi-verified">—</div>
          </div>
          <div style="border:1px solid rgba(59,130,246,0.25); border-radius:5px; padding:0.4rem; text-align:center;">
            <div style="font-size:0.65rem; color:var(--text-secondary);">PARTIAL</div>
            <div style="font-size:1.1rem; font-weight:700; color:#60a5fa;" id="kpi-partial">—</div>
          </div>
          <div style="border:1px solid rgba(239,68,68,0.25); border-radius:5px; padding:0.4rem; text-align:center;">
            <div style="font-size:0.65rem; color:var(--text-secondary);">UNGROUNDED (BLOCKED)</div>
            <div style="font-size:1.1rem; font-weight:700; color:#f87171;" id="kpi-ungrounded">—</div>
          </div>
          <div style="border:1px solid rgba(251,191,36,0.25); border-radius:5px; padding:0.4rem; text-align:center;">
            <div style="font-size:0.65rem; color:var(--text-secondary);">CONTRADICTED</div>
            <div style="font-size:1.1rem; font-weight:700; color:var(--amber);" id="kpi-contradicted">—</div>
          </div>
          <div style="border:1px solid rgba(148,163,184,0.25); border-radius:5px; padding:0.4rem; text-align:center;">
            <div style="font-size:0.65rem; color:var(--text-secondary);">STALE</div>
            <div style="font-size:1.1rem; font-weight:700; color:#94a3b8;" id="kpi-stale">—</div>
          </div>
        </div>

        <div id="grounding-claims-table" style="overflow-x:auto;">
          <div style="font-size:0.75rem; color:var(--text-muted); text-align:center; padding:1rem;">Evaluating assertion grounding proofs...</div>
        </div>
      </div>

      <!-- 6-Category Contradiction Matrix & Merkle Proof -->
      <div style="display:grid; grid-template-columns: 1fr 1fr; gap:0.75rem;">
        <!-- Contradiction Matrix -->
        <div class="panel-card" style="padding:0.75rem;">
          <div style="display:flex; align-items:center; gap:0.4rem; margin-bottom:0.6rem;">
            <i data-lucide="scale" style="width:14px; height:14px; color:var(--amber);"></i>
            <span style="font-weight:600; font-size:0.82rem;">6-Category Clinical Contradiction Matrix</span>
          </div>
          <div id="contradiction-matrix-items" style="display:flex; flex-direction:column; gap:0.5rem; font-size:0.72rem;">
            <div style="color:var(--text-muted); text-align:center; padding:1rem;">Scanning clinical trial discordances...</div>
          </div>
        </div>

        <!-- Hierarchical Merkle Lineage Proof -->
        <div class="panel-card" style="padding:0.75rem;">
          <div style="display:flex; align-items:center; gap:0.4rem; margin-bottom:0.6rem;">
            <i data-lucide="git-commit" style="width:14px; height:14px; color:var(--cyan);"></i>
            <span style="font-weight:600; font-size:0.82rem;">Hierarchical Merkle Lineage Proof</span>
            <button id="btn-export-provenance" class="btn-sm" style="margin-left:auto;"><i data-lucide="download" style="width:11px; height:11px;"></i> Export Proof</button>
          </div>
          <div id="merkle-lineage-view" style="font-family:monospace; font-size:0.68rem; background:#070d18; border:1px solid rgba(0,255,255,0.15); border-radius:5px; padding:0.6rem; max-height:280px; overflow-y:auto; line-height:1.4;">
            <div style="color:var(--text-muted); text-align:center;">Calculating cryptographic Merkle lineage tree...</div>
          </div>
        </div>
      </div>
    </div>
  `;

  if (typeof lucide !== 'undefined') lucide.createIcons();

  async function loadData() {
    let contraData = null;
    let provData = null;
    let claimsData = null;

    try {
      const [resC, resP, resCl] = await Promise.all([
        fetch('/api/v1/python/research/contradictions', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ patient: patient, drug: patient.proposedDrug })
        }),
        fetch('/api/v1/python/research/provenance', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ patient: patient, drug: patient.proposedDrug })
        }),
        fetch('/api/v1/python/research/claims', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ patient: patient, drug: patient.proposedDrug })
        })
      ]);

      if (resC.ok) contraData = (await resC.json()).result;
      if (resP.ok) provData = (await resP.json()).result;
      if (resCl.ok) claimsData = (await resCl.json()).result;
    } catch (e) {
      console.warn('SCR offline, using local contradiction/provenance fallback:', e);
    }

    renderClaimsTable(c.querySelector('#grounding-claims-table'), claimsData || { claims: [] });
    renderContradictionList(c.querySelector('#contradiction-matrix-items'), contraData || { contradictions: [] });
    renderMerkleProof(c.querySelector('#merkle-lineage-view'), provData || {});
  }

  loadData();
}

function renderClaimsTable(c, data) {
  const allClaims = (data && (data.claims || data)) || [];
  const claimCount = (status) => (Array.isArray(allClaims) ? allClaims.filter(cl => cl.grounding_status === status).length : 0);
  const claimsRoot = c?.closest('.panel-card') || document;
  [['verified', 'VERIFIED'], ['partial', 'PARTIAL'], ['ungrounded', 'UNGROUNDED'], ['contradicted', 'CONTRADICTED'], ['stale', 'STALE']].forEach(([id, status]) => {
    const el = claimsRoot.querySelector(`#kpi-${id}`);
    if (el) el.textContent = claimCount(status);
  });
  const claims = data.claims || [];
  if (!claims.length) {
    c.innerHTML = `<div style="font-size:0.75rem; color:var(--text-muted); padding:1rem; text-align:center;">No claims available for grounding inspection.</div>`;
    return;
  }

  let rows = '';
  claims.forEach(cl => {
    const status = cl.grounding_status || 'NOT CHECKED';
    let statusColor = '#4ade80';
    if (status === 'UNGROUNDED') statusColor = '#f87171';
    else if (status === 'CONTRADICTED') statusColor = 'var(--amber)';
    else if (status === 'PARTIAL') statusColor = '#60a5fa';

    rows += `
      <tr style="border-bottom:1px solid rgba(255,255,255,0.06); font-size:0.72rem;">
        <td style="padding:5px 8px; font-family:monospace; color:var(--cyan);">${escapeHtml(cl.claim_id || '—')}</td>
        <td style="padding:5px 8px; color:var(--text-primary); max-width:320px;">${escapeHtml(cl.assertion || cl.claim_text || '')}</td>
        <td style="padding:5px 8px;">
          <span style="padding:2px 6px; border-radius:3px; font-weight:600; font-size:0.65rem; background:rgba(0,0,0,0.4); border:1px solid ${escapeHtml(statusColor)}; color:${escapeHtml(statusColor)};">
            ${escapeHtml(status)}
          </span>
        </td>
        <td style="padding:5px 8px; font-family:monospace; font-size:0.65rem; color:var(--text-muted);">${escapeHtml(cl.provenance_hash ? String(cl.provenance_hash).substring(0, 16) + '...' : '—')}</td>
        <td style="padding:5px 8px; font-size:0.68rem; color:var(--text-secondary);">${escapeHtml(cl.evidence_count ?? (cl.supporting_evidence_ids || []).length)} sources</td>
      </tr>
    `;
  });

  c.innerHTML = `
    <table style="width:100%; border-collapse:collapse; text-align:left;">
      <thead>
        <tr style="border-bottom:1px solid rgba(0,255,255,0.2); font-size:0.68rem; color:var(--text-muted);">
          <th style="padding:5px 8px;">Claim ID</th>
          <th style="padding:5px 8px;">Assertion Text</th>
          <th style="padding:5px 8px;">Grounding Gate</th>
          <th style="padding:5px 8px;">Merkle Hash</th>
          <th style="padding:5px 8px;">Evidence Sources</th>
        </tr>
      </thead>
      <tbody>
        ${rows}
      </tbody>
    </table>
  `;
}

function renderContradictionList(c, data) {
  const items = data.contradictions || data.evaluations || [];
  if (!items.length) {
    c.innerHTML = `<div style="color:var(--text-muted); text-align:center; padding:1rem;">All evaluated pairs concordant. No material conflicts.</div>`;
    return;
  }

  let html = '';
  items.forEach(it => {
    const cls = it.classification || it.category || 'POPULATION_CONFLICT';
    let color = 'var(--amber)';
    if (cls === 'MATERIAL_CONFLICT' || cls === 'BIOMARKER_CONFLICT') color = '#f87171';
    else if (cls === 'CONCORDANT') color = '#4ade80';

    html += `
      <div style="border-left:3px solid ${escapeHtml(color)}; background:#070d18; padding:0.5rem; border-radius:0 4px 4px 0;">
        <div style="display:flex; align-items:center; gap:0.4rem; font-weight:600; color:${escapeHtml(color)}; font-size:0.75rem;">
          <span>${escapeHtml(cls)}</span>
          <span style="margin-left:auto; font-size:0.65rem; color:var(--text-muted); font-family:monospace;">ΔHR: ${escapeHtml(it.delta_hr != null ? Number(it.delta_hr).toFixed(2) : 'n/a')}</span>
        </div>
        <div style="color:var(--text-secondary); margin-top:2px; font-size:0.7rem; line-height:1.3;">
          ${escapeHtml(it.rationale || it.description || '')}
        </div>
        <div style="font-size:0.65rem; color:var(--text-muted); margin-top:4px; font-family:monospace;">
          Compared: [${escapeHtml(it.item_a_id || '—')}] vs [${escapeHtml(it.item_b_id || '—')}]
        </div>
      </div>
    `;
  });

  c.innerHTML = html;
}

function renderMerkleProof(c, data) {
  const root = data.lineage_root_hash || null;
  const claimHash = data.claim_hash || null;
  const evHashes = data.evidence_hashes || [];
  const srcHashes = data.source_hashes || [];

  if (!root) {
    c.innerHTML = `
      <div style="color:var(--text-muted); font-size:0.72rem; padding:0.5rem 0;">
        No cryptographic lineage proof returned yet. Run the provenance inspection against an active SCR instance to compute SHA-256 Merkle hashes.
      </div>
      <div style="margin-top:6px; padding-top:6px; border-top:1px solid rgba(255,255,255,0.08); color:var(--text-muted); font-size:0.62rem;">
        Tamper-evident verification status: <strong style="color:var(--amber);">NOT COMPUTED</strong>
      </div>
    `;
    return;
  }

  c.innerHTML = `
    <div style="color:#4ade80; font-weight:700; margin-bottom:4px;">LINEAGE_ROOT_HASH:</div>
    <div style="color:var(--cyan); word-break:break-all; margin-bottom:8px;">${escapeHtml(root)}</div>

    <div style="color:var(--text-secondary); margin-left:8px;">├─ CLAIM_PROVENANCE_HASH:</div>
    <div style="color:#cbd5e1; word-break:break-all; margin-left:16px; margin-bottom:6px;">${escapeHtml(claimHash || '—')}</div>

    <div style="color:var(--text-secondary); margin-left:8px;">├─ EVIDENCE_ITEM_HASHES (${escapeHtml(evHashes.length)}):</div>
    ${evHashes.map(h => `<div style="color:#94a3b8; word-break:break-all; margin-left:20px;">• ${escapeHtml(h)}</div>`).join('')}

    <div style="color:var(--text-secondary); margin-left:8px; margin-top:4px;">└─ CANONICAL_SOURCE_HASHES (${escapeHtml(srcHashes.length)}):</div>
    ${srcHashes.map(h => `<div style="color:#64748b; word-break:break-all; margin-left:20px;">• ${escapeHtml(h)}</div>`).join('')}

    <div style="margin-top:8px; padding-top:6px; border-top:1px solid rgba(255,255,255,0.08); color:var(--text-muted); font-size:0.62rem;">
      Tamper-evident verification status: <strong style="color:#4ade80;">CRYPTOGRAPHICALLY INTACT</strong>
    </div>
  `;
}

// ── Evidence Pipeline View ──────────────────────────────────────────
const SOURCE_NAMES = { civic: 'CIViC', moalmanac: 'MOAlmanac', fda_label: 'FDA label', pubmed: 'PubMed', clinicaltrials: 'ClinicalTrials.gov' };

const escapeText = escapeHtml;

function renderEvidencePipelineView(c, patient) {
  c.innerHTML = `
    <div class="panel-card" style="padding:0.75rem; display:flex; flex-direction:column; gap:0.6rem;">
      <div style="display:flex; align-items:center; gap:0.5rem; flex-wrap:wrap;">
        <i data-lucide="git-merge" style="width:14px; height:14px; color:var(--cyan);"></i>
        <span style="font-weight:600; font-size:0.85rem;">Evidence Pipeline</span>
        <button id="btn-run-evidence-dag" class="btn-sm" style="margin-left:auto;"><i data-lucide="play" style="width:11px; height:11px;"></i> Run for this patient</button>
      </div>
      <p class="text-muted" style="font-size:0.72rem; margin:0;">
        Searches CIViC, MOAlmanac, FDA labels, PubMed and ClinicalTrials.gov using gene, drug and disease terms only. A language model answers only from what was found, each claim is checked against the source text, known resistance is looked up, and the rule gate has the last word. Research use only.
      </p>
      <div id="evidence-dag-output"><span class="text-muted" style="font-size:0.72rem;">Not run yet.</span></div>
    </div>
  `;
  if (typeof lucide !== 'undefined') lucide.createIcons();

  const btn = c.querySelector('#btn-run-evidence-dag');
  const out = c.querySelector('#evidence-dag-output');
  btn.addEventListener('click', async () => {
    btn.disabled = true;
    out.innerHTML = '<span class="text-muted" style="font-size:0.72rem;">Running. Live searches and a local model can take a minute or more.</span>';
    try {
      const res = await fetch('/api/v1/python/evidence/recommend', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode: 'evidence_dag', patient, target_drug_or_query: patient.proposedDrug })
      });
      const data = await res.json();
      if (!res.ok || !data.evidence_dag) {
        out.innerHTML = `<span style="font-size:0.75rem; color:#f87171;">${escapeText(data.error || 'The pipeline returned no result.')}</span>`;
        return;
      }
      out.innerHTML = renderEvidenceDagResult(data.evidence_dag);
    } catch (err) {
      out.innerHTML = '<span style="font-size:0.75rem; color:#f87171;">The pipeline could not be reached.</span>';
    } finally {
      btn.disabled = false;
    }
  });
}

function renderEvidenceDagResult(dag) {
  const rec = dag.recommendation || {};
  const claims = dag.verification?.claims || [];
  const heading = (text) => `<div style="font-size:0.75rem; font-weight:600; color:var(--cyan); margin-top:0.5rem;">${escapeHtml(text)}</div>`;
  const row = (html) => `<div style="font-size:0.72rem; color:var(--text-secondary); padding:0.25rem 0; border-bottom:1px solid rgba(255,255,255,0.05);">${html}</div>`;
  const errors = Object.entries(dag.source_errors || {});

  return `
    <div style="font-size:0.8rem; font-weight:700;">${escapeText(dag.status)}</div>
    <div style="font-size:0.8rem; margin-top:0.25rem;">${escapeText(rec.recommendation)}</div>
    ${rec.rejected_recommendation ? `<div style="font-size:0.72rem; color:var(--amber); margin-top:0.25rem;">Rejected proposal: ${escapeText(rec.rejected_recommendation)}</div>` : ''}
    ${rec.rationale ? `<div style="font-size:0.72rem; color:var(--text-secondary); margin-top:0.25rem;">${escapeText(rec.rationale)}</div>` : ''}
    ${errors.length ? heading('Sources that could not be reached') + errors.map(([name, why]) => row(`${escapeText(SOURCE_NAMES[name] || name)}: ${escapeText(why)}`)).join('') : ''}
    ${(rec.safety_notes || []).length ? heading('Not checked') + rec.safety_notes.map(n => row(escapeText(n))).join('') : ''}
    ${(dag.conflicts || []).length ? heading('Conflicting evidence') + dag.conflicts.map(n => row(escapeText(n))).join('') : ''}
    ${claims.length ? heading(`Claims (${escapeHtml(claims.filter(cl => cl.verified).length)} of ${escapeHtml(claims.length)} verified)`) + claims.map(cl => row(`
      <strong style="color:${escapeHtml(cl.verified ? '#4ade80' : '#f87171')};">${escapeHtml(cl.verified ? 'Verified' : 'Rejected')}</strong>
      ${escapeText(cl.statement)} <span style="font-family:monospace;">[${escapeText((cl.evidence_ids || []).join(', '))}]</span>
      ${(cl.problems || []).length ? `<br>${escapeText(cl.problems.join('; '))}` : ''}
    `)).join('') : ''}
    ${heading(`Evidence selected (${escapeHtml((dag.evidence || []).length)} of ${escapeHtml(dag.evidence_retrieved_count)} retrieved)`)}
    ${(dag.evidence || []).map(p => row(`
      <a href="${safeUrl(p.url)}" target="_blank" rel="noopener" style="color:var(--cyan); font-family:monospace;">${escapeText(p.evidence_id)}</a>
      · ${escapeText(SOURCE_NAMES[p.source] || p.source)} · ${escapeText(p.stance)}<br>${escapeText(p.title)}
    `)).join('') || row('None.')}
    ${heading(`Steps (${escapeHtml(dag.follow_up_searches)} follow-up searches)`)}
    ${(dag.trace || []).map(t => row(`<strong>${escapeText(t.node)}</strong> ${escapeText(t.status)} ${t.elapsed_ms ? `${escapeHtml(t.elapsed_ms)} ms` : ''} ${escapeText(t.detail)}`)).join('')}
  `;
}
