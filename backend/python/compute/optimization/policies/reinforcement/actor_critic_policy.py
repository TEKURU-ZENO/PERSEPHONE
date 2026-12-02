import torch
from backend.python.compute.optimization.policies.reinforcement.weights import load_weights
from backend.python.compute.optimization.policies.base import BasePolicy
from backend.python.compute.optimization.algorithms.actor_critic import ActorCriticNetwork

class ActorCriticPolicy(BasePolicy):
  """
  Trained Actor-Critic Policy evaluator.
  """
  def __init__(self, model_path=None):
    super().__init__("actor_critic")
    self.model = ActorCriticNetwork()
    self.weights = load_weights(self.model, model_path, "actor_critic")
    self.model.eval()

  def select_action(self, state):
    with torch.no_grad():
      state_t = torch.tensor(state, dtype=torch.float32).unsqueeze(0)
      probs, _ = self.model(state_t)
      return int(probs.argmax(dim=-1).item())
