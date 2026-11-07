import os
import sys
import unittest

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..')))
from backend.python.compute.graph.pathfinding import find_causal_path

class TestGraph(unittest.TestCase):
  def test_no_variants_no_pathway(self):
    self.assertEqual(find_causal_path("example"), ([], []))

  def test_variant_pathway(self):
    nodes, edges = find_causal_path("example", ["BRCA1 c.1961delA"])
    
    # Should include brca1 mutation, and olaparib drug
    node_types = [n["type"] for n in nodes]
    node_ids = [n["id"] for n in nodes]

    self.assertIn("Mutation", node_types)
    self.assertIn("Drug", node_types)
    self.assertIn("brca1-mut", node_ids)
    self.assertIn("olaparib", node_ids)

if __name__ == '__main__':
  unittest.main()
