import os
import json
import re

from backend.python.compute.optimization.paths import runs_dir

class ExperimentTracker:
  """
  Lightweight run logger for oncology optimization runs.
  """
  @staticmethod
  def create_run_directory(base_dir=None):
    base_dir = base_dir or runs_dir()
    if not os.path.exists(base_dir):
      os.makedirs(base_dir)
      
    # Scan for existing RUN folders
    # The next number after the highest, so a removed folder never makes two runs share a name.
    numbers = [int(m.group(1)) for d in os.listdir(base_dir) for m in [re.fullmatch(r"RUN-(\d+)", d)] if m]
    run_num = max(numbers, default=0) + 1
    run_name = f"RUN-{run_num:03d}"
    
    run_path = os.path.join(base_dir, run_name)
    os.makedirs(run_path, exist_ok=False)
    return run_path, run_name

  @staticmethod
  def log_experiment_run(patient, policy_name, metrics, rewards, losses, hyperparameters=None):
    run_path, run_name = ExperimentTracker.create_run_directory()
    
    # Save metadata
    metadata = {
      "runName": run_name,
      "policyName": policy_name,
      "patientId": patient.patient_id,
      "hyperparameters": hyperparameters or {},
      "finalMetrics": metrics
    }
    
    with open(os.path.join(run_path, "metadata.json"), "w") as f:
      json.dump(metadata, f, indent=2)
      
    # Save reward/loss history curves
    with open(os.path.join(run_path, "reward_curves.csv"), "w") as f:
      f.write("epoch,reward,loss\n")
      for idx in range(len(rewards)):
        loss_val = losses[idx] if idx < len(losses) else 0.0
        f.write(f"{idx},{rewards[idx]},{loss_val}\n")
        
    return run_name
