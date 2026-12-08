/**
 * Mission Control Component
 * Renders the primary system status and command header (Palantir style).
 */

import { escapeHtml } from '../../utils/escape.js';
import { patientStore } from '../../state/patient.store.js';
import { PatientService } from '../../services/patient.service.js';
import { openPatientEntry } from '../patient-entry/PatientEntry.js';

export function initMissionControl(containerEl) {
  // HTML layout
  containerEl.innerHTML = `
    <div class="branding">
      <div class="logo-icon"></div>
      <div class="logo-text">
        <h1>PERSEPHONE OS</h1>
        <span>Digital Twin Operating Environment (DTOE)</span>
      </div>
    </div>

    <!-- MISSION STATS BOARD -->
    <div class="mission-stats-board">
      <div class="stat-widget">
        <span class="widget-label">Patients</span>
        <span class="widget-value text-cyan" id="patient-count-val">0</span>
      </div>
      <div class="stat-divider"></div>
      <div class="stat-widget">
        <span class="widget-label">Running Sims</span>
        <span class="widget-value text-amber" id="sim-count-val">0</span>
      </div>
      <div class="stat-divider"></div>
      <div class="stat-widget">
        <span class="widget-label">Agent Board</span>
        <span class="widget-value text-muted" id="agent-status-val">STANDBY</span>
      </div>
    </div>

    <div class="control-actions">
      <div class="patient-selector-container">
        <label for="patient-select">Patient:</label>
        <select id="patient-select" class="patient-dropdown"></select>
        <button id="btn-new-patient" class="btn-sm" type="button">New patient</button>
        <button id="btn-remove-patient" class="btn-sm" type="button">Remove</button>
      </div>
    </div>
  `;

  const dropdown = containerEl.querySelector('#patient-select');
  const removeBtn = containerEl.querySelector('#btn-remove-patient');

  const refresh = () => {
    const patients = PatientService.getAllPatients();
    const activeId = patientStore.getActivePatientId();
    containerEl.querySelector('#patient-count-val').textContent = patients.length;
    dropdown.innerHTML = patients.map(p => `
      <option value="${escapeHtml(p.id)}" ${escapeHtml(activeId === p.id ? 'selected' : '')}>${escapeHtml(p.label || p.name || p.id)}${p.diagnosis ? ` (${escapeHtml(p.diagnosis)})` : ''}</option>
    `).join('');
    dropdown.disabled = !patients.length;
    removeBtn.disabled = !patients.length;
  };
  patientStore.subscribe(refresh);

  dropdown.addEventListener('change', (e) => {
    patientStore.setActivePatient(e.target.value);
  });
  containerEl.querySelector('#btn-new-patient').addEventListener('click', () => openPatientEntry());
  removeBtn.addEventListener('click', () => {
    PatientService.removePatient(patientStore.getActivePatientId());
    window.location.reload();
  });
}
