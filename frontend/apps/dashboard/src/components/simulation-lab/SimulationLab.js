/**
 * Simulation Lab Component
 * Renders parameter sliders, strategy selectors, and comparative metrics.
 * Decouples equations and links variables directly to the Parameter Registry.
 */

import { escapeHtml } from '../../utils/escape.js';
import { SimulatorService } from '../../services/simulator.service.js';
import { renderSimulationChart } from './SimulationChart.js';
import { patientStore } from '../../state/patient.store.js';
import { parameterRegistry } from '../../data/parameters.js';

// A slider starting point for the simulation, not a measurement of the patient.
const DEFAULT_RESISTANCE_RATIO = 5.0;

export function initSimulationLab(containerEl) {
  let activePatient = patientStore.getActivePatient();
  let factualStrategy = 'mtd';
  let counterfactualStrategy = 'none';

  // Default control bounds
  let mtdDose = 10;
  let dosingInterval = 7;
  let resistanceRatio = activePatient.modelParams?.resistanceRatio ?? DEFAULT_RESISTANCE_RATIO;
  let calibratedOverrides = null;

  // Subscribe to store updates (swapping patient resets defaults)
  patientStore.subscribe((patient) => {
    activePatient = patient;
    resistanceRatio = patient.modelParams?.resistanceRatio ?? DEFAULT_RESISTANCE_RATIO;
    
    // Re-run simulation under new patient baseline
    runSimulation();
  });

  // Render HTML structure
  function renderLayout() {
    containerEl.innerHTML = `
      <div class="sim-lab-layout">
        <div id="sim-epistemic-banner" style="padding:0.45rem 0.65rem; margin-bottom:0.6rem; border-radius:4px; font-size:0.7rem; background:rgba(251,191,36,0.08); border:1px solid rgba(251,191,36,0.3); color:var(--amber);">
          <strong>SANDBOX SIMULATION HYPOTHESIS:</strong> Mechanistic ODE curves under uncalibrated parameters illustrate theoretical clonal competition only and do not predict clinical patient outcomes.
        </div>
        <!-- TOP CONTROLS ROW -->
        <div class="sim-controls-panel">
          <div class="sliders-col">
            <div class="control-group">
              <label for="mtd-dose-slider">
                MTD Dose Level: <strong id="mtd-dose-val">${escapeHtml(mtdDose)}</strong> U
              </label>
              <input type="range" id="mtd-dose-slider" min="5" max="20" step="1" value="${escapeHtml(mtdDose)}">
            </div>

            <div class="control-group" style="margin-top: 0.5rem;">
              <label for="dose-interval-slider">
                Dosing Interval: <strong id="dose-interval-val">${escapeHtml(dosingInterval)}</strong> Days
              </label>
              <input type="range" id="dose-interval-slider" min="3" max="21" step="1" value="${escapeHtml(dosingInterval)}">
            </div>

            <div class="control-group" style="margin-top: 0.5rem;">
              <label for="resistance-ratio-slider">
                Resistant Fraction: <strong id="resistance-ratio-val">${escapeHtml(resistanceRatio.toFixed(1))}</strong>%
              </label>
              <input type="range" id="resistance-ratio-slider" min="0" max="50" step="0.5" value="${escapeHtml(resistanceRatio)}">
            </div>

            <div style="margin-top: 0.75rem; display:flex; flex-direction:column; gap:0.35rem;">
              <button id="btn-toggle-benchmark-preset" class="btn-secondary-action" type="button" style="width: 100%; font-size: 0.75rem; padding: 4px 8px;">
                <i data-lucide="database"></i> <span>Load Benchmark Parameters (Bruchovsky Patient #1)</span>
              </button>
              <button id="btn-fit-calibrated-twin" class="btn-secondary-action" type="button" style="width: 100%; font-size: 0.75rem; padding: 4px 8px;">
                <i data-lucide="activity"></i> <span>Calibrate Patient Twin (&ge;3 Serial Visits)</span>
              </button>
              <div id="calibrated-twin-status" style="font-size:0.68rem; color:var(--text-secondary);"></div>
            </div>
          </div>

          <!-- Parameter Grounding Metadata Cards -->
          <div class="parameter-evidence-col" id="param-evidence-drawer">
            <!-- Dynamically Populated -->
          </div>
        </div>

        <!-- STRATEGY SELECTOR ROW -->
        <div class="strategy-selector-row">
          <div class="strategy-column">
            <h5>Primary Regimen Policy</h5>
            <div class="radio-group">
              <label><input type="radio" name="factual-strategy" value="mtd" ${escapeHtml(factualStrategy === 'mtd' ? 'checked' : '')}> Continuous MTD</label>
              <label><input type="radio" name="factual-strategy" value="metronomic" ${escapeHtml(factualStrategy === 'metronomic' ? 'checked' : '')}> Metronomic</label>
              <label><input type="radio" name="factual-strategy" value="adaptive" ${escapeHtml(factualStrategy === 'adaptive' ? 'checked' : '')}> Adaptive v1 (Rule Engine)</label>
            </div>
          </div>

          <div class="strategy-column">
            <h5>Alternative Scenario</h5>
            <select id="counterfactual-strategy-select" class="patient-dropdown" style="width:100%; margin-top:0.25rem;">
              <option value="none" ${escapeHtml(counterfactualStrategy === 'none' ? 'selected' : '')}>None (Render Primary Only)</option>
              <option value="mtd" ${escapeHtml(counterfactualStrategy === 'mtd' ? 'selected' : '')}>Compare with Continuous MTD</option>
              <option value="metronomic" ${escapeHtml(counterfactualStrategy === 'metronomic' ? 'selected' : '')}>Compare with Metronomic</option>
              <option value="adaptive" ${escapeHtml(counterfactualStrategy === 'adaptive' ? 'selected' : '')}>Compare with Adaptive v1</option>
            </select>
          </div>
        </div>

        <!-- CHART FRAME -->
        <div class="sim-chart-container">
          <canvas id="simulation-chart-canvas"></canvas>
        </div>

        <!-- DELTA RESULTS DASHBOARD -->
        <div id="sim-metrics-dashboard"></div>
      </div>
    `;

    // Bind event listeners
    const doseSlider = containerEl.querySelector('#mtd-dose-slider');
    const intervalSlider = containerEl.querySelector('#dose-interval-slider');
    const resSlider = containerEl.querySelector('#resistance-ratio-slider');
    const counterfactualSelect = containerEl.querySelector('#counterfactual-strategy-select');

    doseSlider.addEventListener('input', (e) => {
      mtdDose = parseInt(e.target.value);
      containerEl.querySelector('#mtd-dose-val').textContent = mtdDose;
      runSimulation();
    });

    intervalSlider.addEventListener('input', (e) => {
      dosingInterval = parseInt(e.target.value);
      containerEl.querySelector('#dose-interval-val').textContent = dosingInterval;
      runSimulation();
    });

    resSlider.addEventListener('input', (e) => {
      resistanceRatio = parseFloat(e.target.value);
      containerEl.querySelector('#resistance-ratio-val').textContent = resistanceRatio.toFixed(1);
      runSimulation();
    });

    containerEl.querySelectorAll('input[name="factual-strategy"]').forEach(radio => {
      radio.addEventListener('change', (e) => {
        factualStrategy = e.target.value;
        runSimulation();
      });
    });

    counterfactualSelect.addEventListener('change', (e) => {
      counterfactualStrategy = e.target.value;
      runSimulation();
    });

    const btnBenchmark = containerEl.querySelector('#btn-toggle-benchmark-preset');
    if (btnBenchmark) {
      btnBenchmark.addEventListener('click', () => {
        if (calibratedOverrides && calibratedOverrides.benchmarkLabel) {
          // Reset to defaults
          calibratedOverrides = null;
          resistanceRatio = activePatient.modelParams?.resistanceRatio ?? DEFAULT_RESISTANCE_RATIO;
          resSlider.value = resistanceRatio;
          containerEl.querySelector('#resistance-ratio-val').textContent = resistanceRatio.toFixed(1);
          btnBenchmark.innerHTML = '<i data-lucide="database"></i> <span>Load Benchmark Parameters (Bruchovsky Patient #1)</span>';
          btnBenchmark.classList.remove('btn-primary-action');
          btnBenchmark.classList.add('btn-secondary-action');
        } else {
          // Load authentic Bruchovsky Patient #1 benchmark parameters
          calibratedOverrides = {
            alpha1: 0.0349,
            alpha2: 0.010,
            ES: 0.0541,
            ER: 0.0,
            aRS: 2.0,
            aSR: 2.0,
            K: 200.0,
            benchmarkLabel: 'Bruchovsky Patient #1'
          };
          resistanceRatio = 0.5;
          resSlider.value = resistanceRatio;
          containerEl.querySelector('#resistance-ratio-val').textContent = resistanceRatio.toFixed(1);
          btnBenchmark.innerHTML = '<i data-lucide="rotate-ccw"></i> <span>Reset from Benchmark Parameters</span>';
          btnBenchmark.classList.remove('btn-secondary-action');
          btnBenchmark.classList.add('btn-primary-action');
        }
        if (typeof lucide !== 'undefined') lucide.createIcons();
        runSimulation();
      });
    }

    const btnCalibTwin = containerEl.querySelector('#btn-fit-calibrated-twin');
    if (btnCalibTwin) {
      btnCalibTwin.addEventListener('click', async () => {
        const statusEl = containerEl.querySelector('#calibrated-twin-status');
        const obs = (activePatient.serialMeasurements || activePatient.observations || []).filter(o => o && o.value != null);
        statusEl.textContent = 'Calibrating serial observations via SCR...';
        try {
          const resp = await fetch('/api/v1/python/twin/calibrate-forecast', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ observations: obs, modality: activePatient.modality || 'psa', horizon_days_ahead: 84 })
          });
          const payload = await resp.json();
          const res = payload.result || {};
          if (res.status !== 'CALIBRATED') {
            statusEl.textContent = res.reason || 'Calibration refused: >= 3 serial longitudinal measurements required.';
            return;
          }
          const badge = document.getElementById('simulator-epistemic-badge');
          if (badge) badge.textContent = 'Calibrated Twin';
          statusEl.textContent = `Calibrated (${res.selected_model?.name || 'model'}) on ${res.n_observations} visits; identifiability: ${res.identifiability?.status || 'checked'}.`;
        } catch (err) {
          statusEl.textContent = 'Calibrated twin service unreachable.';
        }
      });
    }
  }

  // Core execution trigger
  async function runSimulation() {
    if (!containerEl.querySelector('#simulation-chart-canvas')) {
      renderLayout();
    }

    const canvas = containerEl.querySelector('#simulation-chart-canvas');
    if (!canvas) return;

    // Simulation settings
    const controlParams = {
      mtdDose,
      dosingInterval,
      initialResistantRatio: resistanceRatio,
      duration: 180
    };

    if (calibratedOverrides) {
      if (calibratedOverrides.alpha1 != null) {
        controlParams.alpha1 = calibratedOverrides.alpha1;
        controlParams.alpha2 = calibratedOverrides.alpha2;
        controlParams.ES = calibratedOverrides.ES;
        controlParams.ER = calibratedOverrides.ER != null ? calibratedOverrides.ER : 0.0;
        controlParams.aRS = calibratedOverrides.aRS;
        controlParams.aSR = calibratedOverrides.aSR;
        controlParams.K = calibratedOverrides.K;
      }
      const activeDrug = (activePatient.proposedDrug || '').toLowerCase();
      if (calibratedOverrides[activeDrug]) {
        controlParams.ES = calibratedOverrides[activeDrug].ES;
        controlParams.ER = calibratedOverrides[activeDrug].ER;
      }
    }

    // Factual runs
    const factualSim = await SimulatorService.simulateTrajectory(activePatient, factualStrategy, controlParams);
    
    // Check if counterfactual is selected
    const showCounterfactual = counterfactualStrategy !== 'none' && counterfactualStrategy !== factualStrategy;
    
    let counterfactualSim = null;
    let comparison = null;

    if (showCounterfactual) {
      comparison = await SimulatorService.evaluateCounterfactual(activePatient, factualStrategy, counterfactualStrategy, controlParams);
      counterfactualSim = comparison.counterfactual;
    }

    // Render chart canvas
    renderSimulationChart(canvas, factualSim.timeline, counterfactualSim ? counterfactualSim.timeline : null);

    // Update Comparison Dashboard
    const dashboard = containerEl.querySelector('#sim-metrics-dashboard');
    if (dashboard) {
      updateDashboardUI(dashboard, factualSim, counterfactualSim, comparison);
    }

    // Update parameter registry metadata
    const evidenceDrawer = containerEl.querySelector('#param-evidence-drawer');
    if (evidenceDrawer) {
      updateEvidenceUI(evidenceDrawer);
    }

    // Dynamic header feedback (Palantir style active sims count)
    const runningSimsVal = document.getElementById('sim-count-val');
    if (runningSimsVal) {
      runningSimsVal.textContent = showCounterfactual ? '2' : '1';
    }
  }

  // Populate Parameter Grounding list dynamically
  function updateEvidenceUI(parent) {
    // Select relevant parameters based on active patient sliders
    const p1 = parameterRegistry.alpha1;
    const p2 = parameterRegistry.alpha2;
    const p3 = parameterRegistry.ES;

    parent.innerHTML = `
      <div class="evidence-sub-card">
        <div class="evidence-header">
          <span class="evidence-title"><i data-lucide="book-marked"></i> Evidence Grounding Registry</span>
        </div>
        <div class="evidence-content-scroll">
          <div class="evidence-item">
            <span class="evidence-param"><strong>${escapeHtml(p1.symbol)}</strong> Proliferation (Sensitive): <strong>${escapeHtml(p1.value)}</strong></span>
            <span class="evidence-ref">${escapeHtml(p1.citation)} <a href="https://pubmed.ncbi.nlm.nih.gov/${escapeHtml(p1.pmid)}" target="_blank">PMID: ${escapeHtml(p1.pmid)} <i data-lucide="external-link" style="width:8px;"></i></a></span>
          </div>
          <div class="evidence-item">
            <span class="evidence-param"><strong>${escapeHtml(p2.symbol)}</strong> Proliferation (Resistant): <strong>${escapeHtml(p2.value)}</strong> (Fitness cost α₂ < α₁)</span>
            <span class="evidence-ref">${escapeHtml(p2.citation)} <a href="https://pubmed.ncbi.nlm.nih.gov/${escapeHtml(p2.pmid)}" target="_blank">PMID: ${escapeHtml(p2.pmid)} <i data-lucide="external-link" style="width:8px;"></i></a></span>
          </div>
          <div class="evidence-item">
            <span class="evidence-param"><strong>${escapeHtml(p3.symbol)}</strong> Efficacy (Sensitive): <strong>${escapeHtml(p3.value)}</strong></span>
            <span class="evidence-ref">${escapeHtml(p3.citation)} <a href="https://pubmed.ncbi.nlm.nih.gov/${escapeHtml(p3.pmid)}" target="_blank">PMID: ${escapeHtml(p3.pmid)} <i data-lucide="external-link" style="width:8px;"></i></a></span>
          </div>
        </div>
      </div>
    `;

    if (typeof lucide !== 'undefined') {
      lucide.createIcons();
    }
  }

  // Generate comparison HTML table
  function updateDashboardUI(parent, factual, counterfactual, comparison) {
    if (!counterfactual) {
      parent.innerHTML = `
        <div class="metrics-grid">
          <div class="metric-card-sim">
            <span>Time-to-Progression (TTP)</span>
            <span class="${escapeHtml(factual.timeToProgression >= 180 ? 'text-green' : 'text-amber')}">
              ${factual.timeToProgression >= 180 ? '>180 Days' : `${escapeHtml(factual.timeToProgression.toFixed(0))} Days`}
            </span>
          </div>
          <div class="metric-card-sim">
            <span>Cumulative Dose Administered</span>
            <span class="text-cyan">${escapeHtml(factual.cumulativeDose.toFixed(0))} Units</span>
          </div>
          <div class="metric-card-sim">
            <span>Max Systemic Toxicity</span>
            <span class="${escapeHtml(factual.maxToxicity > 100 ? 'text-red glow-red-text' : 'text-cyan')}">
              ${escapeHtml(factual.maxToxicity.toFixed(0))}
            </span>
          </div>
        </div>
        ${factual.maxToxicity > 100 ? `
          <div class="tox-alert-banner">
            <i data-lucide="alert-triangle"></i>
            <span>WARNING: Systemic toxicity exceeds safe threshold (100). Initiate clinical holiday.</span>
          </div>
        ` : ''}
      `;
    } else {
      const metrics = comparison.metrics;
      
      const doseDeltaHTML = metrics.doseDelta > 0 
        ? `<span class="text-green">Saved ${escapeHtml(metrics.doseDelta.toFixed(0))} Units (${escapeHtml(metrics.doseSavedPercent.toFixed(0))}%)</span>` 
        : metrics.doseDelta < 0 
        ? `<span class="text-red">Increased ${escapeHtml(Math.abs(metrics.doseDelta).toFixed(0))} Units (${escapeHtml(Math.abs(metrics.doseSavedPercent).toFixed(0))}%)</span>` 
        : `<span class="text-muted">No Delta</span>`;

      const ttpDeltaHTML = metrics.ttpDelta > 0 
        ? `<span class="text-green">Gained ${escapeHtml(metrics.ttpDelta.toFixed(0))} Days</span>` 
        : metrics.ttpDelta < 0 
        ? `<span class="text-red">Lost ${escapeHtml(Math.abs(metrics.ttpDelta).toFixed(0))} Days</span>` 
        : `<span class="text-muted">No Delta</span>`;

      const toxDeltaHTML = metrics.toxDelta > 0 
        ? `<span class="text-green">Reduced by ${escapeHtml(metrics.toxDelta.toFixed(0))}</span>` 
        : metrics.toxDelta < 0 
        ? `<span class="text-red">Increased by ${escapeHtml(Math.abs(metrics.toxDelta).toFixed(0))}</span>` 
        : `<span class="text-muted">No Delta</span>`;

      parent.innerHTML = `
        <div class="causal-comparison-table-wrapper">
          <table class="causal-comparison-table">
            <thead>
              <tr>
                <th>Clinical Metric</th>
                <th>Primary regimen</th>
                <th>Alternative regimen</th>
                <th>Difference</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td><strong>Time-to-Progression (TTP)</strong></td>
                <td>${factual.timeToProgression >= 180 ? '> 180d' : `${escapeHtml(factual.timeToProgression.toFixed(0))}d`}</td>
                <td>${counterfactual.timeToProgression >= 180 ? '> 180d' : `${escapeHtml(counterfactual.timeToProgression.toFixed(0))}d`}</td>
                <td>${ttpDeltaHTML}</td>
              </tr>
              <tr>
                <td><strong>Cumulative Treatment Dose</strong></td>
                <td>${escapeHtml(factual.cumulativeDose.toFixed(0))} Units</td>
                <td>${escapeHtml(counterfactual.cumulativeDose.toFixed(0))} Units</td>
                <td>${doseDeltaHTML}</td>
              </tr>
              <tr>
                <td><strong>Max Systemic Toxicity</strong></td>
                <td>${escapeHtml(factual.maxToxicity.toFixed(0))}</td>
                <td>${escapeHtml(counterfactual.maxToxicity.toFixed(0))}</td>
                <td>${toxDeltaHTML}</td>
              </tr>
            </tbody>
          </table>
        </div>
      `;
    }

    if (typeof lucide !== 'undefined') {
      lucide.createIcons();
    }
  }

  // Initial trigger
  runSimulation();

  const handleCalibration = (e) => {
    calibratedOverrides = e.detail.overrides;
    runSimulation();
  };
  document.addEventListener('calibrate-tumor-efficacies', handleCalibration);
}
