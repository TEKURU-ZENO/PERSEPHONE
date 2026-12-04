/**
 * Digital Twin Biobank Component
 * Browses TCGA cohorts, compares CCLE matches, performs simulator calibration,
 * and traces dataset provenance.
 */

import { escapeHtml } from '../../utils/escape.js';
import { FeatureStoreService } from '../../services/feature.store.service.js';
import { TwinBuilderService } from '../../services/twin.builder.service.js';
import { patientStore } from '../../state/patient.store.js';

export function renderBiobank(containerEl) {
  let activePatient = patientStore.getActivePatient();
  let matchedLines = [];
  let selectedLineId = null;
  let activeTwin = null;
  let tcgaCohort = null;

  function renderLayout() {
    containerEl.innerHTML = `
      <div class="biobank-container">
        <!-- TOP SECTION: ACTIVE TWIN PROVENANCE -->
        <div class="biobank-header-card">
          <div class="biobank-header-title">
            <i data-lucide="database"></i>
            <span>DIGITAL TWIN BUILDER & PROVENANCE</span>
          </div>
          <div class="provenance-details-row" id="provenance-audit-box">
            <!-- Populated dynamically -->
          </div>
        </div>

        <div class="biobank-workspace-split">
          <!-- LEFT COLUMN: CCLE REFERENCE CELL LINES -->
          <div class="biobank-column">
            <h4 class="column-title"><i data-lucide="shuffle"></i> GDSC2 / DepMap Experimental Cell Lines (In Vitro Only)</h4>
            <div style="font-size:0.68rem; color:var(--amber); margin-bottom:0.4rem;">
              Population: <code>EXPERIMENTAL_CANCER_MODEL</code> — Preclinical cell-line IC50s are never patient-calibrated clinical predictions.
            </div>
            <div id="cell-lines-matching-list" class="cell-lines-list-frame">
              <div class="terminal-line text-muted">> Calculating Jaccard similarity matrices...</div>
            </div>
          </div>

          <!-- RIGHT COLUMN: TCGA SURVIVAL COHORT -->
          <div class="biobank-column">
            <h4 class="column-title"><i data-lucide="trending-up"></i> TCGA-OV Cohort Survival</h4>
            <div id="tcga-cohort-statistics" class="cohort-stats-frame">
              <div class="terminal-line text-muted">> Fetching cohort outcomes...</div>
            </div>
          </div>
        </div>
      </div>
    `;

    if (typeof lucide !== 'undefined') lucide.createIcons();

    loadData();
  }

  async function loadData() {
    // 1. Fetch cohorts & cell lines
    tcgaCohort = await FeatureStoreService.getCohorts();
    const patientVariants = activePatient.genomics.variants;
    matchedLines = await FeatureStoreService.matchCellLine(patientVariants, activePatient.diagnosis);
    
    // Select best match by default
    if (matchedLines.length > 0) {
      selectedLineId = matchedLines[0].cellLine.cellLineId;
    }

    // 2. Build twin contract
    await compileTwin();

    // 3. Render sub-components
    renderProvenance();
    renderCellLines();
    renderCohortStats();
  }

  async function compileTwin() {
    try {
      activeTwin = await TwinBuilderService.buildDataDrivenTwin(activePatient, selectedLineId);
    } catch (e) {
      console.error(e);
    }
  }

  function renderProvenance() {
    const box = containerEl.querySelector('#provenance-audit-box');
    if (!box || !activeTwin) return;

    box.innerHTML = `
      <div class="provenance-info-block">
        <span class="prov-lbl">Twin Compiled:</span>
        <strong class="prov-val text-cyan">${escapeHtml(activeTwin.twinId)}</strong>
      </div>
      <div class="provenance-info-block">
        <span class="prov-lbl">Matched Model:</span>
        <strong class="prov-val text-purple">${escapeHtml(activeTwin.genomics.matchedCellLine)} (Jaccard: ${escapeHtml((activeTwin.genomics.jaccardScore * 100).toFixed(0))}%)</strong>
      </div>
      <div class="provenance-audit-trail">
        <span class="prov-lbl">Provenance Sources:</span>
        <div class="sources-badge-row">
          ${activeTwin.provenance.sources.map(src => `
            <span class="source-badge">
              <strong>${escapeHtml(src.dataset)}</strong> <small>(${escapeHtml(src.version)})</small>
              ${src.cellLine ? ` : ${escapeHtml(src.cellLine)}` : ''}
            </span>
          `).join('')}
        </div>
      </div>
    `;
  }

  function renderCellLines() {
    const list = containerEl.querySelector('#cell-lines-matching-list');
    if (!list) return;

    if (matchedLines.length === 0) {
      list.innerHTML = `<div class="terminal-line text-muted">> No reference models matching patient genomics.</div>`;
      return;
    }

    list.innerHTML = '';
    matchedLines.forEach(item => {
      const line = item.cellLine;
      const isSelected = line.cellLineId === selectedLineId;

      const div = document.createElement('div');
      div.className = `cell-line-item-card ${isSelected ? 'selected' : ''}`;
      
      div.innerHTML = `
        <div class="cell-line-info-top">
          <div class="cell-title-col">
            <strong class="cell-name">${escapeHtml(line.cellLineId)}</strong>
            <span class="cell-tissue">${escapeHtml(line.tissueOrigin)} tissue</span>
          </div>
          <span class="jaccard-match-badge ${escapeHtml(item.jaccardScore > 0 ? 'text-green' : 'text-muted')}">
            ${escapeHtml((item.jaccardScore * 100).toFixed(0))}% Jaccard Match
          </span>
        </div>
        <div class="cell-line-details">
          <span>Mutations: <strong class="text-purple">${escapeHtml(line.mutations.join(', '))}</strong></span>
          <span>Expression: <small style="color:var(--text-muted);">
            ${Object.entries(line.expression).map(([g, v]) => `${escapeHtml(g)}:${escapeHtml(v.toFixed(1))}`).join(' | ')}
          </small></span>
        </div>
        <div class="cell-line-pharmacology">
          <span>Sensitivity IC50 (uM):</span>
          <div class="ic50-row">
            ${Object.entries(line.drugSensitivity).map(([drug, ic50]) => `
              <span class="ic50-badge ${escapeHtml(ic50 < 0.1 ? 'sensitive' : 'resistant')}">
                ${escapeHtml(drug)}: <strong>${escapeHtml(ic50.toFixed(2))}</strong>
              </span>
            `).join('')}
          </div>
        </div>
        <div class="cell-line-actions">
          <button class="btn-calibrate-params" data-id="${escapeHtml(line.cellLineId)}">
            ${escapeHtml(isSelected ? '✓ Sandbox Hypothesis Applied' : 'Apply Preclinical Sandbox Hypothesis')}
          </button>
        </div>
      `;

      // Button listener
      div.querySelector('.btn-calibrate-params').addEventListener('click', async () => {
        selectedLineId = line.cellLineId;
        await compileTwin();
        renderProvenance();
        renderCellLines();
        
        // Notify simulator parameter overrides
        const overrides = activeTwin.pharmacology.calibratedEfficacies;
        if (overrides) {
          document.dispatchEvent(new CustomEvent('calibrate-tumor-efficacies', {
            detail: {
              cellLineId: line.cellLineId,
              overrides: overrides
            }
          }));
        }
      });

      list.appendChild(div);
    });
  }

  function renderCohortStats() {
    const stats = containerEl.querySelector('#tcga-cohort-statistics');
    if (!stats) return;

    if (!tcgaCohort) {
      stats.innerHTML = `<div class="terminal-line text-muted">> No cohort survival metrics loaded.</div>`;
      return;
    }

    stats.innerHTML = `
      <div class="tcga-cohort-metadata">
        <h5>${escapeHtml(tcgaCohort.name)}</h5>
        <p>Demographic patients: <strong>${escapeHtml(tcgaCohort.patientCount)}</strong> | Primary tumor: <strong>${escapeHtml(tcgaCohort.disease)}</strong></p>
      </div>

      <!-- Cohort demographics distributions -->
      <div class="stage-dist-bar-frame">
        <span class="bar-lbl">Stage distribution:</span>
        <div class="stage-dist-bar">
          ${Object.entries(tcgaCohort.stageDistribution).map(([stage, count]) => {
            const pct = (count / tcgaCohort.patientCount) * 100;
            return `
              <div class="stage-bar-segment" style="width: ${escapeHtml(pct)}%;" title="${escapeHtml(stage)}: ${escapeHtml(count)} patients (${escapeHtml(pct.toFixed(0))}%)">
                ${escapeHtml(stage)}
              </div>
            `;
          }).join('')}
        </div>
      </div>

      <!-- Kaplan-Meier Survival Outcomes Table -->
      <table class="survival-km-table">
        <thead>
          <tr>
            <th>Timepoint</th>
            <th>KM Survival Rate</th>
          </tr>
        </thead>
        <tbody>
          ${tcgaCohort.survivalCurve.map(pt => {
            return `
              <tr>
                <td>${escapeHtml(pt.timeDays.toFixed(0))} Days</td>
                <td class="text-amber">${escapeHtml((pt.survivalRate * 100).toFixed(1))}%</td>
              </tr>
            `;
          }).join('')}
        </tbody>
      </table>
    `;
  }

  // Subscribe to store updates
  patientStore.subscribe((patient) => {
    activePatient = patient;
    if (containerEl.querySelector('#provenance-audit-box')) {
      loadData();
    }
  });

  // Initial layout
  renderLayout();
}
