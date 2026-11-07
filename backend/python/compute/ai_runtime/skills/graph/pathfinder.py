from backend.python.compute.graph.pathfinding import find_causal_path

class GraphPathfinderSkill:
  """
  Skill executing graph path searches from a patient's variants.
  """
  @staticmethod
  def find_path(patient_id, variants=None):
    nodes, edges = find_causal_path(patient_id, variants)
    return nodes
