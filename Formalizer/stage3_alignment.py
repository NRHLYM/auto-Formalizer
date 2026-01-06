"""
Formalizer/stage3_alignment.py

This is the Stage 3 controller for semantic alignment.
"""

import json
import re
from modules.llm_modules import LLMModules
from modules.data_structures import ConceptualGraph, ConceptNode, NodeStatus
from modules.knowledge_base import save_verified_nodes
from modules.knowledge_graph_manager import KnowledgeGraphManager

class SemanticAlignmentModule:
    """
    Implements the Back-Translation and ASCC process from the paper.
    """

    def __init__(self):
        self.llm = LLMModules()
        print("[SemanticAlignmentModule] (Stage 3) Initialized.")

    def _normalize_node_name(self, name: str) -> str:
        """
        [Critical Fix] Name normalization logic consistent with Stage 2.
        Compress multi-line, multi-space to single line, single space, and lowercase.
        """
        return re.sub(r"\s+", " ", str(name)).strip().lower()

    def run(self,
            original_statement: str,
            synthesized_cache: dict[str, str],
            graph: ConceptualGraph,
            image_path: str = None) -> tuple[bool, dict]:
        """
        Main method: Execute complete semantic alignment check.
        Returns (is_consistent, report_dict)
        """
        print("[Aligner] Step 3.1: Running Back-Translation...")


        back_translated_segments = {}
        build_order = graph.get_build_order()


        for node in build_order:
            node_key = _normalize_node_name(node.name)

            if node_key in synthesized_cache:
                code_chunk = synthesized_cache[node_key]
                print(f"  [Aligner] Back-translating: '{node.name[:50]}...'")

                dep_nl_context = []
                for dep in node.dependencies:
                    dep_key = self._normalize_node_name(dep.name)
                    if dep_key in translated_segments:
                        dep_nl_context.append(
                            f"- {dep.name}: {translated_segments[dep_key]}"
                        )

                context_str = "\n".join(dep_nl_context)
                nl_description = llm.run_translation(
                    node_name=node.name,
                    code_chunk=code_chunk,
                    nl_context=context_str
                )
                back_translated_segments[node_key] = nl_description
            else:
                pass

        if not back_translated_segments:
            print("!! [Aligner] Warning: No back-translation segments generated! (Key matching may still fail)")
            return False, {"consistency_level": "level_3", "error": "No segments to merge"}

        print(f"  [Aligner] Merging {len(back_translated_segments)} back-translation segments...")
        merged_nl_description = self.llm.run_merge_back_translations(
            back_translated_segments
        )
        print(f"  [Aligner] Merged NL (first 200 chars):\n{merged_nl_description[:200]}...")

        # Step 2: Automatic Semantic Consistency Check (ASCC)
        print("\n[Aligner] Step 3.2: Running Semantic Consistency Check (ASCC)...")

        report_json_str = self.llm.run_semantic_check(
            original_nl=original_statement,
            back_translated_nl=merged_nl_description,
            image_path=image_path
        )

        try:
            text = report_json_str.strip()
            report = None

            match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
            if match:
                try:
                    report = json.loads(match.group(1))
                except json.JSONDecodeError:
                    pass

            if report is None:
                start_idx = text.find('{')
                end_idx = text.rfind('}')
                if start_idx != -1 and end_idx != -1:
                    try:
                        json_str = text[start_idx: end_idx + 1]
                        report = json.loads(json_str)
                    except json.JSONDecodeError:
                        pass
            if report is None:
                report = json.loads(text)

            consistency_level = report.get("consistency_level", "level_3")

            is_consistent = (consistency_level == "level_1" or consistency_level == "level_2")

            print(f"[Aligner] ASCC check completed. Semantic consistency: {is_consistent}")

            if is_consistent:
                print(f"\n✅ [Semantic Alignment] Success: Code is semantically consistent with the original problem (Level: {report.get('consistency_level')}).")


            else:
                 print(f"\n!! [Semantic Alignment] Failed: Semantic inconsistency detected (Level: {report.get('consistency_level')}).")
                 print("   (Failed nodes will not be saved to knowledge base)")


            return is_consistent, report

        except json.JSONDecodeError as e:
            print(f"!! [Aligner] Critical error: Cannot parse JSON response from ASCC module. {e}")
            print(f"   Original response:\n{report_json_str}")
            report = {
                "consistency_level": "level_3",
                "discrepancies": ["ASCC module returned invalid JSON."],
                "recommendations": []
            }
            return False, report