import { escapeHtml } from '../../utils/escape.js';
/**
 * Patient Card Component
 * Renders patient identity metadata, clinical summaries, and somatic mutation logs.
 */

export function renderPatientCard(containerEl, patient) {
  // Split somatic variants into bullet list
  const variantsHTML = patient.genomics.variants.map(v => `
    <div class="mutation-item">
      <div class="mutation-meta">
        <span class="mutation-gene">${escapeHtml(v.gene)}</span>
        <span class="mutation-change">${escapeHtml(v.variant || '')}${v.effect ? ` (${escapeHtml(v.effect)})` : ''}</span>
      </div>
      ${v.consequence ? `<div class="mutation-consequence">${escapeHtml(v.consequence)}</div>` : ''}
      <div class="mutation-stats">
        <span>VAF: <strong>${escapeHtml(v.VAF ?? 'Not recorded')}</strong></span>
        <span>Class: <strong>${escapeHtml(v.classification || 'Not recorded')}</strong></span>
      </div>
    </div>
  `).join('');

  containerEl.innerHTML = `
    <!-- Demographics -->
    <div class="patient-info-card">
      <div class="patient-avatar">${escapeHtml(patient.avatar)}</div>
      <div class="patient-meta">
        <h3>${escapeHtml(patient.name)}</h3>
        <p>${[patient.age !== null && patient.age !== undefined ? `${escapeHtml(patient.age)} y/o` : null, patient.gender, patient.stage].filter(Boolean).join(' • ') || 'No demographics recorded'}</p>
      </div>
    </div>

    <!-- Quick Stats -->
    <div class="patient-metrics-row">
      <div class="patient-metric-tile">
        <span>Diagnosis</span>
        <span style="font-size:0.75rem; font-weight:600; color:var(--text-primary); margin-top:0.25rem;">
          ${escapeHtml(patient.diagnosis || 'Not recorded')}
        </span>
      </div>
      <div class="patient-metric-tile">
        <span>eGFR</span>
        <span style="font-size:0.75rem; font-weight:600; color:var(--text-primary); margin-top:0.25rem;">
          ${escapeHtml(patient.labs?.eGFR ?? 'Not measured')}
        </span>
      </div>
    </div>

    <!-- Summary Box -->
    <div class="patient-summary">
      ${escapeHtml(patient.clinicalSummary || 'No clinical summary recorded.')}
    </div>

    <!-- Genomics List -->
    <div class="genomics-section">
      <h4><i data-lucide="dna" style="width:12px; height:12px; vertical-align:middle; margin-right:4px;"></i> Somatic Variant Matrix</h4>
      <div class="mutations-list">
        ${variantsHTML}
      </div>
    </div>
  `;

  // Bind icons
  if (typeof lucide !== 'undefined') {
    lucide.createIcons();
  }
}
