class BasePolicy:
  """
  Abstract Base Class interface for all pluggable clinical policies.
  """
  def __init__(self, name):
    self.name = name
    # What the policy's decisions rest on; learned policies replace this with their checkpoint status.
    self.weights = "rule-based, no learned weights"

  def select_action(self, state):
    """
    Given a 6D environment state observation, returns action index in [0, 4].
    """
    raise NotImplementedError
