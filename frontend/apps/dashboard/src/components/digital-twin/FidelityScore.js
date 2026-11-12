import { escapeHtml } from '../../utils/escape.js';
/**
 * Digital Twin Fidelity Score Component
 * Displays the completeness and verification metrics for the active patient twin.
 */

const REQUIRED_LABS = ['eGFR', 'AST_ALT_xULN', 'ANC', 'platelets', 'QTc'];

export function renderFidelityScore(containerEl, patient) {
  const labs = patient.labs || {};
  const checks = [
    { label: 'Diagnosis recorded', done: Boolean(patient.diagnosis) },
    { label: 'Variants recorded', done: (patient.variants || []).length > 0 },
    { label: 'Safety labs recorded', done: REQUIRED_LABS.every(lab => labs[lab] !== undefined && labs[lab] !== null) },
    { label: 'Proposed drug recorded', done: Boolean(patient.proposedDrug) },
    { label: 'Timeline recorded', done: (patient.timeline || []).length > 0 }
  ];
  const doneCount = checks.filter(check => check.done).length;
  const score = Math.round((doneCount / checks.length) * 100);

  containerEl.innerHTML = `
    <div class="fidelity-card">
      <div class="fidelity-header">
        <h4>Record Completeness</h4>
        <span class="fidelity-score-value glow-cyan-text">${escapeHtml(doneCount)} / ${escapeHtml(checks.length)}</span>
      </div>

      <div class="fidelity-gauge-track">
        <div class="fidelity-gauge-bar" style="width: ${escapeHtml(score)}%;"></div>
      </div>

      <ul class="fidelity-checklist">
        ${checks.map(check => `
          <li class="${escapeHtml(check.done ? 'checked' : '')}">
            <i data-lucide="${escapeHtml(check.done ? 'check' : 'minus')}" class="check-icon"></i>
            <span>${escapeHtml(check.label)}</span>
          </li>
        `).join('')}
      </ul>
    </div>
  `;

  // Re-trigger icon binding for the checked lists
  if (typeof lucide !== 'undefined') {
    lucide.createIcons({
      attrs: {
        style: 'width: 12px; height: 12px; stroke-width: 3px;'
      },
      nameAttr: 'data-lucide'
    });
  }
}
