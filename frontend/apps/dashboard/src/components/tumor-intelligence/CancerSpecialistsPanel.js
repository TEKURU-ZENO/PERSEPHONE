import { escapeHtml } from '../../utils/escape.js';
/**
 * Cancer Specialists Panel UI Component
 * One specialist per cancer type: tumor vs normal, outcome risk and a genome-wide gene table.
 * Every value shown comes from the API.
 */

const API_BASE = '/api/v1/python/tumor-intelligence/cancers';
const POLL_MS = 3000;

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function fmt(value, digits = 3) {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—';
}

function pct(value, digits = 1) {
  return typeof value === 'number' && Number.isFinite(value) ? `${(value * 100).toFixed(digits)}%` : '—';
}

async function requestJson(url, payload) {
  const res = await fetch(url, payload === undefined ? {} : {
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

function table(headers, rows) {
  return `<div style="overflow-x:auto;"><table style="width:100%; font-size:0.75rem; border-collapse:collapse;">
    <thead><tr>${headers.map((h) => `<th style="text-align:left; padding:0.25rem 0.5rem; border-bottom:1px solid rgba(148,163,184,0.3);">${esc(h)}</th>`).join('')}</tr></thead>
    <tbody>${rows.map((r) => `<tr>${r.map((c) => `<td style="padding:0.25rem 0.5rem;">${esc(c)}</td>`).join('')}</tr>`).join('')}</tbody>
  </table></div>`;
}

function validationLabel(scheme) {
  return scheme === 'held_out_sites' ? 'whole hospital sites held out' : 'whole patients held out (too few sites to hold out sites)';
}

function tissueModelNote(model) {
  if (!model || model.version !== 'v2') {
    return '';
  }
  const v = model.validation || {};
  const warning = v.warning ? `<p style="font-size:0.75rem; font-weight:600; color:var(--amber);">${esc(v.warning)}</p>` : '';
  return `${warning}<p class="text-muted" style="font-size:0.75rem;">Calls now come from a newer model, trained on the GDC pipeline, with thresholds from ${esc(model.thresholdSource)}. ${esc(v.summary || '')} The figures below describe the older model and are kept for comparison.</p>`;
}

function tissueSection(section, model) {
  if (section.status !== 'trained') {
    return `<h5>Tumor vs normal tissue</h5><div class="empty-terminal-prompt">No model for this cancer. ${esc(section.reason)}</div>`;
  }
  const m = section.metrics;
  return `<h5>Tumor vs normal tissue</h5>
    ${tissueModelNote(model)}
    <div style="display:flex; gap:0.5rem; flex-wrap:wrap; margin-bottom:0.5rem;">
      ${statTile('Held-out AUROC', fmt(m.auroc, 4))}
      ${statTile(`Best single gene (${escapeHtml(section.single_gene)})`, fmt(m.single_gene_auroc, 4))}
      ${statTile('Atlas gene panel', fmt(m.atlas_panel_auroc, 4))}
      ${statTile('Samples decided', pct(m.decided_fraction))}
      ${statTile('Missed tumors / false calls', `${escapeHtml(m.missed_tumors)} / ${escapeHtml(m.false_tumor_calls)}`)}
      ${statTile('Stage I AUROC', `${escapeHtml(fmt(m.stage1_auroc))} (N=${escapeHtml(m.stage1_n)})`)}
    </div>
    <p class="text-muted" style="font-size:0.75rem;">${esc(m.n_tumor)} tumors and ${esc(m.n_normal)} normal samples, ${esc(validationLabel(section.validation_scheme))}. ${section.normal_source === 'GTEx'
    ? `Normal samples come from healthy GTEx donors (${esc((section.gtex_tissues || []).join(', '))}), a different study converted to this scale, so part of this AUROC may reflect that difference.`
    : 'Normal samples are neighbouring tissue from cancer patients, so this does not show screening ability.'}</p>
    ${table(['Held-out sample', 'Recorded', 'Model call', 'Tumor probability'],
    section.held_out_examples.map((e) => [e.barcode, e.recorded, e.call === 'MALIGNANT' ? 'TUMOR' : e.call === 'BENIGN' ? 'NORMAL_TISSUE' : e.call, pct(e.probability)]))}`;
}

function outcomeSection(section) {
  if (section.status !== 'trained') {
    return `<h5>Outcome risk</h5><div class="empty-terminal-prompt">No model for this cancer. ${esc(section.reason)}</div>`;
  }
  const m = section.metrics;
  const by = m.concordance_by_features;
  const verdict = section.adds_to_clinical
    ? 'Genomic features beat clinical variables in TCGA, but no genomic model replicated in an outside test, so this cancer now uses the clinical model only.'
    : 'Genomic features did not reliably beat clinical variables here, so this cancer uses the clinical model only.';
  return `<h5>Outcome risk (${esc(section.endpoint)})</h5>
    <div style="display:flex; gap:0.5rem; flex-wrap:wrap; margin-bottom:0.5rem;">
      ${statTile('Clinical variables C', fmt(by.clinical))}
      ${statTile('Atlas panel C', fmt(by.atlas_panel))}
      ${statTile('Transcriptome C', fmt(by.transcriptome))}
      ${statTile('With mutations C', fmt(by.transcriptome_mutations))}
      ${statTile('Gain over clinical', `${escapeHtml(m.gain_over_clinical >= 0 ? '+' : '')}${escapeHtml(fmt(m.gain_over_clinical))} (${escapeHtml(fmt(m.gain_ci95[0]))} to ${escapeHtml(fmt(m.gain_ci95[1]))})`)}
    </div>
    <p class="text-muted" style="font-size:0.75rem;">${esc(verdict)} ${esc(m.n_patients)} patients and ${esc(m.n_events)} events, ${esc(validationLabel(section.validation_scheme))}. Clinical inputs: ${esc(m.clinical_variables.join(', '))}.</p>`;
}

function geneRows(rows) {
  return rows.map((r) => [
    r.gene, r.oncokb_role || '—', r.driver_evidence || '—', pct(r.mutation_frequency), fmt(r.selection_ratio, 1), pct(r.amplified_frequency), pct(r.deep_deleted_frequency),
    fmt(r.tumor_vs_normal_log2fc, 2), r.fda_target ? 'Yes' : 'No', r.vital_tissues_with_protein ?? '—',
  ]);
}

const GENE_HEADERS = ['Gene', 'OncoKB role', 'Driver evidence', 'Mutated', 'Selection ratio', 'Amplified', 'Deep deleted', 'Tumor vs normal log2', 'FDA target', 'Vital tissues with protein'];

function targetSection(detail) {
  const { targets, geneNotice: notice } = detail;
  const c = targets.counts;
  return `<h5>Genome-wide gene table</h5>
    <p class="text-muted" style="font-size:0.75rem;">${esc(c.genes_profiled)} genes profiled, with mutations from ${esc(detail.n_mutation_samples)} samples (${esc(detail.mutation_source)}). ${esc(notice)}</p>
    <div style="display:flex; gap:0.5rem; align-items:center; margin-bottom:0.5rem;">
      <label style="font-size:0.75rem;">Look up a gene <input id="cs-gene" type="text" placeholder="TP53" /></label>
      <button id="cs-gene-run" class="btn-secondary-action"><span>Look up</span></button>
    </div>
    <div id="cs-gene-result"></div>
    <div style="font-size:0.8rem; font-weight:600; margin-top:0.5rem;">Known driver candidates (${esc(c.known_driver_candidates)})</div>
    ${targets.known_drivers.length ? table(GENE_HEADERS, geneRows(targets.known_drivers.slice(0, 10))) : '<div class="text-muted" style="font-size:0.75rem;">None met the criteria.</div>'}
    <div style="font-size:0.8rem; font-weight:600; margin-top:0.5rem;">Surface protein candidates (${esc(c.surface_target_candidates)})</div>
    ${targets.surface_targets.length ? table(GENE_HEADERS, geneRows(targets.surface_targets.slice(0, 10))) : '<div class="text-muted" style="font-size:0.75rem;">None, or this cancer has too few normal samples to compare.</div>'}`;
}

function parseExpression(text) {
  const expression = {};
  text.split(/\r?\n/).forEach((line) => {
    const [gene, value] = line.trim().split(/[\t,]/);
    if (gene && value !== undefined && !Number.isNaN(Number(value))) expression[gene] = Number(value);
  });
  return expression;
}

function externalWarning(external) {
  if (!external || !external.tested) {
    return 'This cancer has no test outside TCGA, so this result is unconfirmed on other laboratories\' data.';
  }
  const run = external.secondRun;
  const parts = [];
  if (run.tissue.meets_criteria === false) parts.push('tissue calls missed the external criteria');
  if (run.outcome.inUse && !run.outcome.replicated) parts.push('the genomic risk score did not replicate');
  if (!run.typeCheck.meetsCriteria) parts.push('the cancer type check refused too many of this cancer\'s samples');
  return parts.length ? `Outside TCGA, ${parts.join(', ')}.` : '';
}

function externalSection(external) {
  if (!external || !external.tested) {
    return `<h5>Tested outside TCGA</h5><div class="empty-terminal-prompt">Not tested. No suitable outside cohort was available, so all results here are TCGA only.</div>`;
  }
  const row = (label, run) => (run ? [
    label,
    run.tissue.auroc === null || run.tissue.auroc === undefined ? '—' : fmt(run.tissue.auroc, 4),
    pct(run.tissue.tumor_called_tumor),
    pct(run.tissue.normal_called_normal),
    run.outcome.status === 'tested' ? `${fmt(run.outcome.gain)} (${run.outcome.replicated ? 'replicated' : 'not replicated'})` : '—',
    pct(run.typeCheck.correctTopChoice),
    pct(run.typeCheck.ownSamplesRefused),
    pct(run.familiarityRefused),
  ] : null);
  const rows = [row('First run (untouched)', external.firstRun), row('Second run (after gene change)', external.secondRun)].filter(Boolean);
  const warning = externalWarning(external);
  return `<h5>Tested outside TCGA</h5>
    ${warning ? `<div class="empty-terminal-prompt">${esc(warning)}</div>` : ''}
    ${table(['Run', 'AUROC', 'Tumors called tumor', 'Normals called normal', 'Risk gain over clinical', 'Type correct', 'Refused by type check', 'Refused as unfamiliar'], rows)}
    <p class="text-muted" style="font-size:0.75rem;">${esc(external.secondRun.nSamples)} samples from ${esc(external.secondRun.projects.join(', '))}. ${esc(external.notice)}</p>`;
}

function tissueValidation(tissue) {
  if (tissue.status !== 'success') {
    return `<p class="text-muted" style="font-size:0.75rem;">${esc(tissue.reason || '')}</p>`;
  }
  const v = tissue.validation || {};
  const indeterminate = tissue.call === 'INDETERMINATE'
    ? '<p class="text-muted" style="font-size:0.75rem;">Indeterminate: the probability falls between this model\'s two thresholds, so it makes no call.</p>'
    : '';
  const warning = v.warning
    ? `<p style="font-size:0.75rem; font-weight:600; color:var(--amber);" data-testid="tissue-warning">${esc(v.warning)}</p>`
    : '';
  return `${indeterminate}${warning}<p class="text-muted" style="font-size:0.75rem;">Tissue model ${esc(tissue.modelVersion || '')}. ${esc(v.summary || '')}</p>`;
}

function renderScore(el, body) {
  const typeValidation = body.typeCheck && body.typeCheck.validation;
  const similar = body.typeCheck
    ? `<p class="text-muted" style="font-size:0.75rem;">Cancer type check${body.typeCheck.model ? ` (${esc(body.typeCheck.model)})` : ''}: ${esc(pct(body.typeCheck.declaredProbability))} for ${esc(body.code)}. Most similar: ${esc(body.typeCheck.mostLikely.map((c) => `${escapeHtml(c.code)} ${escapeHtml(pct(c.probability))}`).join(', '))}.</p>`
      + (typeValidation ? `<p class="text-muted" style="font-size:0.75rem;">${esc(typeValidation.summary)}</p>` : '')
      + (typeValidation && typeValidation.warning ? `<p style="font-size:0.75rem; font-weight:600; color:var(--amber);" data-testid="type-warning">${esc(typeValidation.warning)}</p>` : '')
      + (typeValidation && typeValidation.gateWarning ? `<p style="font-size:0.75rem; font-weight:600; color:var(--amber);" data-testid="gate-warning">${esc(typeValidation.gateWarning)}</p>` : '')
    : '';
  const notRun = body.familiarity && body.familiarity.status === 'not_run'
    ? `<p class="text-muted" style="font-size:0.75rem;">${esc(body.familiarity.reason)}</p>`
    : '';
  if (body.status !== 'success') {
    el.innerHTML = `<div class="empty-terminal-prompt">${esc(body.reason || body.progress || body.status)}</div>${similar}`;
    return;
  }
  const tissue = body.tumorVsNormal;
  const risk = body.outcomeRisk;
  el.innerHTML = `<div style="display:flex; gap:0.5rem; flex-wrap:wrap;">
    ${statTile('Tissue call', tissue.status === 'success' ? tissue.call : 'No model')}
    ${statTile('Tumor probability', tissue.status === 'success' ? pct(tissue.tumorProbability) : '—')}
    ${statTile('Risk percentile', risk.status === 'success' ? fmt(risk.riskPercentile, 0) : 'Not available')}
    ${statTile('Risk features used', risk.status === 'success' ? risk.featureSet : '—')}
  </div>
  ${similar}
  ${notRun}
  ${tissueValidation(tissue)}
  ${risk.notice ? `<p class="text-muted" style="font-size:0.75rem;">${esc(risk.notice)}</p>` : ''}
  <p class="text-muted" style="font-size:0.75rem;">${esc(risk.definition || risk.reason || '')}</p>
  ${externalWarning(body.externalValidation) ? `<p class="text-muted" style="font-size:0.75rem;">${esc(externalWarning(body.externalValidation))}</p>` : ''}`;
}

function renderDetail(el, detail) {
  el.innerHTML = `
    <p class="text-muted" style="font-size:0.75rem;">${esc(detail.notice)}</p>
    <div class="val-section-card" style="padding:0.75rem; margin-bottom:0.75rem;">${externalSection(detail.externalValidation)}</div>
    <div class="val-section-card" style="padding:0.75rem; margin-bottom:0.75rem;">${tissueSection(detail.tumor_vs_normal, detail.tissueModel)}</div>
    <div class="val-section-card" style="padding:0.75rem; margin-bottom:0.75rem;">${outcomeSection(detail.outcome)}</div>
    <div class="val-section-card" style="padding:0.75rem; margin-bottom:0.75rem;">${targetSection(detail)}</div>
    <div class="val-section-card" style="padding:0.75rem;">
      <h5>Score an expression profile</h5>
      <p class="text-muted" style="font-size:0.75rem;"><span id="cs-format-notice">${esc(detail.inputNotice)}</span> Upload a two-column file of gene and value. Add age and stage for the risk result.</p>
      <div style="display:flex; gap:0.5rem; flex-wrap:wrap; align-items:center; margin-bottom:0.5rem;">
        <label style="font-size:0.75rem;">Values
          <select id="cs-format">
            <option value="rsem">TCGA RSEM, log2(x + 1)</option>
            <option value="star_tpm">GDC STAR TPM, log2(TPM + 1)</option>
          </select>
        </label>
        <input id="cs-file" type="file" accept=".tsv,.csv,.txt" />
        <label style="font-size:0.75rem;">Age <input id="cs-age" type="number" min="0" max="120" style="width:4.5rem;" /></label>
        <label style="font-size:0.75rem;">Stage (1-4) <input id="cs-stage" type="number" min="1" max="4" style="width:4rem;" /></label>
        <button id="cs-score" class="btn-primary-action"><span>Score</span></button>
      </div>
      <div id="cs-score-result"></div>
    </div>`;

  const geneResult = el.querySelector('#cs-gene-result');
  el.querySelector('#cs-gene-run').addEventListener('click', async () => {
    const query = el.querySelector('#cs-gene').value.trim();
    if (!query) return;
    try {
      const body = await requestJson(`${API_BASE}/genes/${encodeURIComponent(detail.code)}/${encodeURIComponent(query)}`);
      geneResult.innerHTML = body.genes.length ? table(GENE_HEADERS, geneRows(body.genes)) : '<div class="text-muted" style="font-size:0.75rem;">No matching gene in this table.</div>';
    } catch (err) {
      geneResult.innerHTML = `<div class="empty-terminal-prompt">${esc(err.message)}</div>`;
    }
  });

  const scoreResult = el.querySelector('#cs-score-result');
  const formats = detail.inputFormats || {};
  el.querySelector('#cs-format').addEventListener('change', (event) => {
    el.querySelector('#cs-format-notice').textContent = formats[event.target.value] || detail.inputNotice;
    scoreResult.innerHTML = '';
  });
  el.querySelector('#cs-score').addEventListener('click', async () => {
    const file = el.querySelector('#cs-file').files[0];
    if (!file) {
      scoreResult.innerHTML = '<div class="empty-terminal-prompt">Choose an expression file first.</div>';
      return;
    }
    const age = el.querySelector('#cs-age').value;
    const stage = el.querySelector('#cs-stage').value;
    try {
      renderScore(scoreResult, await requestJson(`${API_BASE}/score`, {
        cancerType: detail.code,
        expressionFormat: el.querySelector('#cs-format').value,
        expression: parseExpression(await file.text()),
        clinical: { age: age === '' ? null : Number(age), stage: stage === '' ? null : Number(stage) },
      }));
    } catch (err) {
      scoreResult.innerHTML = `<div class="empty-terminal-prompt">${esc(err.message)}</div>`;
    }
  });
}

export function renderCancerSpecialists(container) {
  async function showCancer(code, output) {
    if (!container.isConnected) return;
    try {
      const detail = await requestJson(`${API_BASE}/detail/${encodeURIComponent(code)}`);
      if (container.querySelector('#cs-cancer').value !== code) return;
      if (detail.status === 'training') {
        output.innerHTML = `<div class="empty-terminal-prompt">Fetching data and training this specialist. This can take a few minutes. ${esc(detail.progress)}</div>`;
        setTimeout(() => showCancer(code, output), POLL_MS);
        return;
      }
      if (detail.status !== 'success') {
        output.innerHTML = `<div class="empty-terminal-prompt">Training failed: ${esc(detail.error)}</div>`;
        return;
      }
      renderDetail(output, detail);
    } catch (err) {
      output.innerHTML = `<div class="empty-terminal-prompt">${esc(err.message)}</div>`;
    }
  }

  async function load() {
    try {
      const { cancers } = await requestJson(API_BASE);
      container.innerHTML = `<div style="display:flex; flex-direction:column; gap:0.75rem; padding:0.5rem;">
        <div>
          <div class="glow-cyan-text" style="font-weight:600; font-size:0.95rem;">Cancer Specialists</div>
          <div class="text-muted" style="font-size:0.75rem;">One model per cancer type, trained on TCGA with Human Protein Atlas annotation. A cancer gets no model where its data cannot support one.</div>
        </div>
        <label style="font-size:0.75rem;">Cancer type
          <select id="cs-cancer">${cancers.map((c) => `<option value="${esc(c.code)}">${esc(c.code)}: ${esc(c.name)}</option>`).join('')}</select>
        </label>
        <div id="cs-detail"><div class="empty-terminal-prompt">Loading...</div></div>
      </div>`;
      const select = container.querySelector('#cs-cancer');
      const output = container.querySelector('#cs-detail');
      select.addEventListener('change', () => {
        output.innerHTML = '<div class="empty-terminal-prompt">Loading...</div>';
        showCancer(select.value, output);
      });
      showCancer(select.value, output);
    } catch (err) {
      container.innerHTML = `<div class="empty-terminal-prompt">${esc(err.message)}</div>`;
    }
  }

  container.innerHTML = '<div class="empty-terminal-prompt">Loading Cancer Specialists...</div>';
  load();
}
