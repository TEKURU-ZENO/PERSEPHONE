import os
import torch

from backend.python.compute.optimization.paths import checkpoint_dir

def save_checkpoint(model, filename, directory=None):
  """
  Saves model parameters safely.
  """
  directory = directory or checkpoint_dir()
  if not os.path.exists(directory):
    os.makedirs(directory)
  path = os.path.join(directory, filename)
  torch.save(model.state_dict(), path)
  return path

def load_checkpoint(model, filename, directory=None):
  """
  Loads weights if existing.
  """
  directory = directory or checkpoint_dir()
  path = os.path.join(directory, filename)
  if os.path.exists(path):
    model.load_state_dict(torch.load(path))
    return True
  return False
