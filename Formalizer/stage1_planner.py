"""
stage1_planner.py

Implements "Stage 1: GoT Decomposition".
- Contains "Simple Planner" logic
"""

from collections import deque
from modules.data_structures import ConceptualGraph, NodeStatus, ConceptNode
from modules.llm_modules import LLMModules
from modules.external_tools import LeanSearchClient
from modules.knowledge_base import load_knowledge_base
from modules.knowledge_graph_manager import KnowledgeGraphManager
import json
import logging


class GoTPlanner:
    """
    Implements the main loop of Stage 1 (GoT Decomposition).
    """

    def __init__(self):
        # Inject all required modules
        self.llm = LLMModules()
        self.lean_search = LeanSearchClient()


        print("GoTPlanner (Stage 1) initialized.")

    def _reconstruct_graph_from_kb(self, root_name: str, subgraph_data: dict) -> ConceptualGraph:
        """
        Helper function: Reconstruct ConceptualGraph object from KB-returned dictionary data.
        """
        # 1. Initialize graph object
        graph = ConceptualGraph(root_name=root_name)

        node_map = {}

        # First create all node instances
        for key, data in subgraph_data.items():
            # Use original name from save time (Original Case)
            name = data.get("original_name", key)

            # Create node
            # Note: parent is set to None temporarily, will be connected later
            node = ConceptNode(name=name)

            # Key: Mark status as GROUNDED and source as VerifiedKB
            # This way Stage 2 will look for code in synthesize_cache or KB instead of regenerating
            node.status = NodeStatus.GROUNDED
            node.grounded_definition = ["VerifiedKB"]

            node_map[key] = node

        # 3. Establish connections (parent -> child)
        for key, data in subgraph_data.items():
            if key not in node_map: continue

            current_node = node_map[key]
            deps = data.get("deps", [])

            for dep_key in deps:
                # Normalize dependency key (prevent case inconsistency)
                norm_dep_key = dep_key.strip().lower()

                if norm_dep_key in node_map:
                    child_node = node_map[norm_dep_key]

                    # Establish connection
                    current_node.dependencies.append(child_node)
                    child_node.parent = current_node
                else:
                    logging.warning(f"  [Reconstruct] Warning: Node '{key}' depends on '{dep_key}', but dependency not in subgraph.")

        # 4. Replace graph root node
        # KB loading is based on key matching, we need to point graph root to the matched node
        root_key = root_name.strip().lower()
        if root_key in node_map:
            # Replace root node
            graph.root = node_map[root_key]
            # Rebuild graph index
            graph.nodes = {n.id: n for n in node_map.values()}
        else:
            logging.warning(f"  [Reconstruct] Warning: Cannot find root node '{root_name}' in loaded data. Returning empty graph.")

        return graph

    def _log_dependency_graph(self, graph: ConceptualGraph):
        """
        [New] Pretty print dependency graph to log and terminal in tree structure
        """
        logging.info("\n" + "=" * 40)
        logging.info("🌳 [Stage 1 Output] Concept dependency graph construction completed")
        logging.info("=" * 40)



    def run(self, informal_statement: str, image_path: str = None) -> ConceptualGraph:
        """
        Main method: Execute complete Stage 1 decomposition process.
        """
        logging.info(f"--- [Stage 1: GoT Decomposition] Start ---")

        final_problem_statement = informal_statement

        if image_path:
            logging.info(f"🖼️ [Multimodal] Image input detected, executing 'text-image fusion'...")
            try:
                enhanced_text = self.llm.run_multimodal_synthesis(informal_statement, image_path)

                # Simple validation that result is not empty
                if enhanced_text and len(enhanced_text.strip()) > 5:
                    logging.info(f"    Original question: {informal_statement[:50]}...")
                    logging.info(f"    Fused question: {enhanced_text[:100]}...")
                    final_problem_statement = enhanced_text
                else:
                    logging.warning("⚠️ [Multimodal] Fusion result is empty or too short, keeping original question.")

            except Exception as e:
                logging.warning(f"⚠️ [Multimodal] Text-image fusion module error ({e}), falling back to original text.")


        graph = ConceptualGraph(root_name=final_problem_statement)

        logging.info(f"[Planner] Step 1: Decompose root node '{graph.root.name}' first...")
        graph.root.status = NodeStatus.TO_SYNTHESIZE

        dependency_names = self.llm.run_expansion_module(graph.root.name, image_path=None)# Decomposition doesn't see image now

        logging.info(f"[Planner] Step 2: Add root node dependencies to queue...")
        for name in dependency_names:
            name_key = name.lower().strip()
            if not name_key: continue


        # =========== [Step 3: BFS loop processing] ===========
        logging.info("[Planner] Step 3: Start 'breadth-first' decomposition and grounding of *child nodes*...")

        MAX_NODES_LIMIT = 50

        while queue:
            if len(graph.nodes) > MAX_NODES_LIMIT:
                logging.warning("🛑 [Planner] Reached max node limit, force stop decomposition!")
                break
            current_node = queue.popleft()
            current_name_key = current_node.name.lower().strip()
            logging.info(f"[Planner] Processing: '{current_node.name}'")

            # 3.1 Check local knowledge base
            if current_name_key in self.verified_kb:
                current_node.status = NodeStatus.GROUNDED
                current_node.grounded_definition = ["VerifiedKB"]
                logging.debug(f"[Planner] -> ✅ GROUNDED (from local knowledge base)")
                continue

            # 3.2 External search (LeanSearch)
            search_results = lean_search.search(current_node.name)

            logging.debug(f"  [Planner] Executing grounding (Text)...")

            # 3.3 LLM grounding judgment
            grounding_result = llm.run_grounding_reasoner(
                concept_name=current_node.name,
                candidates=search_results,
                image_path=None
            )

            final_definitions = []
            if grounding_result.is_found and grounding_result.definitions:
                final_definitions = grounding_result.definitions

            # 3.4 Handle grounding success
            if final_definitions:
                current_node.status = NodeStatus.GROUNDED
                current_node.grounded_definition = final_definitions
                chosen_def = final_definitions[0]

                logging.info(f"[Planner] -> ✅ GROUNDED (Matches: {final_definitions})")
                continue

            current_node.status = NodeStatus.TO_SYNTHESIZE
            logging.info(f"[Planner] -> 🛠️ TO_SYNTHESIZE (will decompose...)")

            dependency_names_loop = self.llm.run_expansion_module(current_node.name, image_path=None)

            for name in dependency_names_loop:
                name_key = name.lower().strip()
                if not name_key: continue

                # Self-reference protection
                if name_key == current_node.name.lower().strip():
                    logging.warning(f"🚫 [LoopGuard] Intercepted self-reference: '{current_node.name}'")
                    continue

                existing_node = graph.find_node_by_name(name_key)

                if existing_node:
                    if existing_node.id == current_node.id:
                        continue

                    def is_ancestor(ancestor_node, target_node):
                        stack = [ancestor_node]
                        visited = set()
                        while stack:
                            curr = stack.pop()
                            if curr.id == target_node.id:
                                return True
                            if curr.id in visited: continue
                            visited.add(curr.id)
                            for dep in curr.dependencies:
                                stack.append(dep)
                        return False

                    # 2. Deep cycle detection:
                    if is_ancestor(existing_node, current_node):
                        logging.warning(
                            f"🛑 [LoopGuard] Intercepted circular dependency: '{current_node.name}' -> '{existing_node.name}'")
                        continue

                    # 3. Link existing node
                    if existing_node not in current_node.dependencies:
                        current_node.dependencies.append(existing_node)
                        logging.info(f"      🔗 [Link] Linked to existing node: {existing_node.name}")

                else:
                    # 4. Node doesn't exist: create new node and enqueue
                    new_node = graph.add_node(name=name, parent=current_node)
                    if name_key not in queue_log:
                        queue.append(new_node)
                        queue_log.add(name_key)
                        logging.info(f"      + [New] Added dependency node: {name}")

        self._log_dependency_graph(graph)

        return graph


def print_graph_tree(node, indent=""):
    """Helper function: Pretty print dependency graph"""
    status_emoji = {
        NodeStatus.GROUNDED: "✅",
        NodeStatus.TO_SYNTHESIZE: "🛠️",
        NodeStatus.TO_EXPAND: "❓"
    }
    def_name = ""
    if node.grounded_definition == "VerifiedKB":
        def_name = " (as: VerifiedKB)"
    elif node.grounded_definition:
        def_name = f" (as: {node.grounded_definition})"

    print(f"{indent}{status_emoji.get(node.status, '❓')} {node.name}{def_name}")
    for dep in node.dependencies:
        print_graph_tree(dep, indent + "  ")


def demonstrate_stage1_to_stage2_interface(graph: ConceptualGraph):
    """
    Demonstrate interface prepared for Stage 2 (.get_build_order())
    """
    print("\n--- [Interface Demo for Stage 2] ---")
    print("Stage 2 (Synthesis) will execute in the following 'bottom-up' order:")

    build_order = graph.get_build_order()

    for i, node in enumerate(build_order):
        print(f"  Step {i + 1}: ", end="")
        if node.status == NodeStatus.GROUNDED:
            if node.grounded_definition == "VerifiedKB":
                print(f"Use local knowledge base (KB) definition '{node.name}'")
            else:
                print(f"Use Mathlib definition '{node.grounded_definition or node.name}'")
        elif node.status == NodeStatus.TO_SYNTHESIZE:
            print(f"**Generate** '{node.name}' (dependencies: {[dep.name for dep in node.dependencies]})")


if __name__ == "__main__":
    # We can run tests here
    print("=" * 40)
    print(" Run Example 1: Koethe Conjecture ")
    print("=" * 40)

    planner = GoTPlanner()
    graph1 = planner.run("""Prove that if $H$ is a subgroup of $G$ of index $n$, then there is a normal subgroup $K$ of $G$ such that $K\leq H$ and $[G:K]\leq n!$""")

    print("\n[Stage 1 Final Output: Dependency Graph]")
    print_graph_tree(graph1.root)

    demonstrate_stage1_to_stage2_interface(graph1)