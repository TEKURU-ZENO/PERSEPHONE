import os
import torch
from backend.python.compute.common.logger import logger


def load_weights(model, model_path, name):
  """Loads a checkpoint and says what happened. A policy with untrained weights says so instead of acting as if trained."""
  if not model_path:
    status = "untrained: no checkpoint was given"
  elif not os.path.exists(model_path):
    status = f"untrained: no checkpoint named {os.path.basename(model_path)}; train this policy first"
  else:
    try:
      model.load_state_dict(torch.load(model_path))
      return f"trained checkpoint {os.path.basename(model_path)}"
    except Exception as err:
      status = f"untrained: the checkpoint {os.path.basename(model_path)} could not be read ({type(err).__name__})"
  logger.warning(f"{name} policy is running with untrained weights ({status}).")
  return status
