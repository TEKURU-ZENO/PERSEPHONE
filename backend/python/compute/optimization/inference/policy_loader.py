import os

from backend.python.compute.optimization.paths import checkpoint_dir
from backend.python.compute.optimization.policies.registry import PolicyRegistry

def load_policy_regimen(policy_name, patient_id=None):
  """
  Retrieves a treatment policy, loading checkpoint weights if required.
  """
  kwargs = {}
  if policy_name in ["dqn", "actor_critic"] and patient_id:
    # Set expected path
    kwargs["model_path"] = os.path.join(checkpoint_dir(), f"{patient_id}_{policy_name}.pt")
    
  return PolicyRegistry.get(policy_name, **kwargs)
