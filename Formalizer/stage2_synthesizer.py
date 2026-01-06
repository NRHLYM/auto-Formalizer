"""
Formalizer/stage2_synthesizer.py
"""

import sys
import os
import re
import concurrent.futures
import threading
import uuid
import subprocess
import logging
import json
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

try:
    from modules.data_structures import ConceptualGraph, ConceptNode, NodeStatus
    from modules.llm_modules import LLMModules
    from modules.external_tools import LeanCompilerClient
    import config
    from modules.knowledge_base import load_knowledge_base
except ImportError as e:
    print(f"Error: Failed to import required modules for stage2_synthesizer. {e}")
    exit(1)
except AttributeError as e:
    print(f"Error: config.py or other modules may be missing necessary definitions. {e}")
    exit(1)

MATH_HEADER_TEMPLATE = [

]

PHYSICS_HEADER_TEMPLATE = [

]


class GoTSynthesizer:
    """
    Implements Stage 2 (GoT Synthesis) main loop.
    """

    def __init__(self):
        try:
            self.llm = LLMModules()
            self.compiler = LeanCompilerClient()
            print("[GoTSynthesizer] Loading verified knowledge base...")
            # [Config] Temporarily disable local KB loading to prevent old dependency interference
            # self.verified_kb = load_knowledge_base()
            self.verified_kb = {}
            print(f"[GoTSynthesizer] Loaded {len(self.verified_kb)} verified nodes.")

        except Exception as e:
            print(f"!! [GoTSynthesizer] Initialization failed: {e}")
            raise

        print("[GoTSynthesizer] (Stage 2) Initialized.")

    def _get_current_header(self):
        """Get the Import list for the current domain based on config"""
        domain = getattr(config, 'CURRENT_DOMAIN', 'math')
        if domain == 'physics':
            return PHYSICS_HEADER_TEMPLATE
        return MATH_HEADER_TEMPLATE

    def _normalize_node_name(self, name: str) -> str:
        return re.sub(r"\s+", " ", str(name)).strip().lower()

    def _collect_transitive_synthesized_code(self, node, synthesized_cache: dict[str, str], grounded_set: set[str]):
        code_like = re.compile(r"^\s*(def|theorem|lemma|structure|inductive|namespace)\b", re.M)

        order: list[str] = []
        seen: set[str] = set()
        missing_not_grounded: set[str] = set()

        def dfs(n):
            for d in getattr(n, "dependencies", []):
                dn = self._normalize_node_name(getattr(d, "name", str(d)))
                if dn not in seen:
                    seen.add(dn)
                    dfs(d)
                    if dn in synthesized_cache:
                        order.append(dn)
                    elif dn in grounded_set:
                        pass
                    else:
                        if dn in self.verified_kb:
                            pass
                        else:
                            missing_not_grounded.add(dn)

        chunks: list[str] = []
        for dep_name in order:
            dep_code = synthesized_cache.get(dep_name, "")
            if dep_code and code_like.search(dep_code):
                chunks.append(f"-- [Dep] {dep_name}\n{dep_code}")

        return chunks, sorted(missing_not_grounded)

    def _collect_transitive_grounded(self, node, synthesized_cache: dict[str, str], grounded_set: set[str]) -> list[str]:
        """
        Collect names from node's transitive dependencies that are grounded.
        """
        order: list[str] = []
        seen: set[str] = set()

        def dfs(n):
            for d in getattr(n, "dependencies", []):
                dn = self._normalize_node_name(getattr(d, "name", str(d)))
                if dn not in seen:
                    seen.add(dn)
                    dfs(d)
                    if dn in grounded_set and dn not in synthesized_cache:
                        order.append(dn)

        dfs(node)
        dedup, seen2 = [], set()
        for n in order:
            if n not in seen2:
                seen2.add(n)
                dedup.append(n)

        return dedup

    def _recursively_paste_from_kb(self,
                                   node_key: str,
                                   final_code_pieces: list[str],
                                   synthesized_cache: dict[str, str],
                                   grounded_set: set[str]):
        if node_key in synthesized_cache or node_key in grounded_set:
            return

        kb_entry = self.verified_kb.get(node_key)

        if not kb_entry or "code" not in kb_entry or "deps" not in kb_entry:
            print(f"!! [Synthesizer] Warning: Cannot find '{node_key}' in KB or entry format is invalid.")
            grounded_set.add(node_key)
            return

        for dep_key in kb_entry.get("deps", []):
            self._recursively_paste_from_kb(
                dep_key, final_code_pieces, synthesized_cache, grounded_set
            )

        print(f"[Synthesizer] Pasting from knowledge base (KB): {node_key}")
        code_from_kb = kb_entry["code"]

        separator = f"-- {'-' * 30}\n-- Node (from KB): {node_key}\n-- {'-' * 30}"
        formatted_code_block = f"{separator}\n{code_from_kb}"
        final_code_pieces.append(formatted_code_block)

        synthesized_cache[normalized_name] = code_from_kb


    def _build_final_code_string(self, final_code_pieces: list[str]) -> str:
        import_lines = list(self._get_current_header())
        code_blocks = []

        for piece in final_code_pieces:
            if not piece or not str(piece).strip():
                continue
            lines = str(piece).splitlines()
            others = []
            for ln in lines:
                if re.match(r"^\s*import\s+.+", ln):
                    import_lines.append(re.sub(r"\s+", " ", ln.strip()))
                else:
                    others.append(ln)
            block = "\n".join(others).strip()
            if block:
                code_blocks.append(block)

        seen = set()
        dedup_imports = []
        for line in import_lines:
            if line not in seen:
                seen.add(line)
                dedup_imports.append(line)

        return "\n".join(dedup_imports) + "\n\n" + ("\n\n".join(code_blocks) if code_blocks else "")

    def _synthesis_worker(self, worker_id: int, node_name: str, prompt_context: str,
                          dep_chunks: list, base_imports: list, stop_event: threading.Event, direct_deps_str: str,
                          image_path: str = None, original_question: str = "", is_root_node: bool = False,known_answer: str = "",problem_id: str = "unknown"):
        """
        Worker: Responsible for generation, semantic pre-check, compilation and reflection.
        """
        threading.current_thread().name = f"Thread-P{problem_id}"
        attempts = getattr(config, 'ATTEMPTS_PER_WORKER', 4)
        current_code = ""
        failed_code = ""
        error_message = ""

        run_uuid = str(uuid.uuid4())[:8]
        unique_request_id = f"P{problem_id}_w{worker_id}_{run_uuid}"
        for attempt in range(attempts):
            if stop_event.is_set(): return None

            logging.debug(f"  [Worker-{worker_id}] Attempt {attempt + 1}/{attempts} ...")

            try:
                # 1. Generate code
                if attempt == 0:
                    current_code = self.llm.run_synthesis_module(node_name, prompt_context, direct_dependency_list=direct_deps_str ,image_path=image_path)
                else:
                    # Reflection and correction
                    current_code = self.llm.run_reflection_module(node_name, prompt_context, failed_code, error_message)

                if not current_code or not current_code.strip():
                    failed_code = current_code
                    error_message = "Empty code from LLM."
                    continue

                final_prompt_context = prompt_context
                if is_root_node and known_answer and attempt == 0:
                    final_prompt_context += f"\n\n-- GROUND TRUTH ANSWER: {known_answer}\n"
                    final_prompt_context += "-- INSTRUCTION: The problem asks to calculate a value. "
                    final_prompt_context += f"The known correct answer is '{known_answer}'. "
                    final_prompt_context += f"You MUST write the final theorem as 'theorem result : [variable] = {known_answer} := by sorry'."

                if attempt == 0 and original_question and is_root_node:
                    logging.debug(f"  [Worker-{worker_id}] (Root Node) Running semantic pre-check...")

                    # 2.1 Temporary back translation
                    back_trans = self.llm.run_back_translation(
                        node_name=node_name,
                        code_chunk=current_code,
                        nl_context="(Context omitted for pre-check)"
                    )

                    # 2.2 Semantic check (ASCC)
                    semantic_report_str = self.llm.run_semantic_check(
                        original_nl=original_question,
                        back_translated_nl=back_trans,
                        image_path=image_path
                    )

                    try:
                        cleaned_json = semantic_report_str.strip()

                        if "```" in cleaned_json:
                            match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned_json, re.DOTALL)
                            if match:
                                cleaned_json = match.group(1)
                            else:
                                cleaned_json = cleaned_json.replace("```json", "").replace("```", "").strip()

                        report = json.loads(cleaned_json)
                        level = report.get("consistency_level", "level_3")

                        if level == "level_3":
                            discrepancies = report.get("discrepancies", [])
                            logging.error(f"❌ [Worker-{worker_id}] Root node semantic error (Level 3). Triggering fast-fail strategy, stopping this Worker.")
                            logging.error(f"   Reason: {discrepancies}")
                            return None

                    except json.JSONDecodeError:
                        logging.warning(f"  [Worker-{worker_id}] Semantic check JSON parse failed, skipping interception, continue compilation.")

                # 3. Compilation process (only executed when semantic check passes or non-root node)

                import_statements = re.findall(r"^(import .*)$", current_code, re.MULTILINE)
                code_without_imports = re.sub(r"^(import .*)$", "", current_code, flags=re.MULTILINE).strip()
                compile_imports = []
                seen_imp = set()
                for ln in base_imports + [*import_statements]:
                    ln = ln.strip()
                    if ln and ln not in seen_imp:
                        seen_imp.add(ln)
                        compile_imports.append(ln)
                full_code_to_compile = "\n\n".join(filter(None, [
                    "\n".join(compile_imports),
                    "\n\n".join(dep_chunks),
                    code_without_imports
                ]))

                comp_result = self.compiler.compile_code(full_code_to_compile, request_id=unique_request_id)

                if comp_result.status == "success":
                    logging.info(f"✅ [Worker-{worker_id}] '{node_name}' compiled successfully!")
                    stop_event.set()
                    return code_without_imports
                else:
                    failed_code = current_code
                    error_message = comp_result.error_message or "Unknown error"
                    logging.debug(f"  [Worker-{worker_id}] Compilation failed: {error_message}...")

            except Exception as e:
                logging.debug(f"!! [Worker-{worker_id}] Exception: {e}")
                error_message = str(e)

        return None

    def run(self, graph: ConceptualGraph, image_path: str = None, known_answer: str = "",problem_id: str = "unknown") -> tuple[str, dict[str, str]]:
        logging.info(f"--- [Stage 2: GoT Synthesis (Concurrent: {config.CONCURRENT_WORKERS})] ---")

        try:
            build_order = graph.get_build_order()
            root_node_name = graph.root.name
            root_node_norm = self._normalize_node_name(root_node_name)
        except Exception as e:
            logging.error(f"!! [Synthesizer] Error: Cannot get build order: {e}")
            return "import Mathlib\n\n-- Error: Failed.", {}

        synthesized_cache = {}
        grounded_set = set()
        final_code_pieces = ["\n".join(self._get_current_header())]

        for node in build_order:
            node_name_clean = node.name.strip()
            node_key = node.name.lower().strip()

            is_root = (self._normalize_node_name(node_name_clean) == root_node_norm)

            if node.status == NodeStatus.GROUNDED:
                if node.grounded_definition == "VerifiedKB":
                    self._recursively_paste_from_kb(node_key, final_code_pieces, synthesized_cache, grounded_set)
                else:
                    grounded_set.add(self._normalize_node_name(node_name_clean))
                continue

            elif node.status == NodeStatus.TO_SYNTHESIZE:
                logging.info(f"  [Synthesizer] Processing: '{node_name_clean}' (Root: {is_root}) ...")

                dep_chunks, missing = self._collect_transitive_synthesized_code(node, synthesized_cache, grounded_set)
                if missing:
                    logging.warning(f"!! [Synthesizer] Missing dependencies: {missing}")
                    continue

                grounded_names = self._collect_transitive_grounded(node, synthesized_cache, grounded_set)
                prompt_context = "\n\n".join(dep_chunks)

                if grounded_names:
                    prompt_context += "\n\n/-- Grounded references available:\n"
                    for g_name in grounded_names:
                        g_node = graph.find_node_by_name(g_name)
                        if g_node and g_node.grounded_definition:
                            if isinstance(g_node.grounded_definition, list):
                                definitions_str = ", ".join(g_node.grounded_definition)
                                prompt_context += f"- {g_name} corresponds to: {definitions_str}\n"
                            else:
                                prompt_context += f"- {g_name} corresponds to: {g_node.grounded_definition}\n"
                            if g_node.grounding_info and "lean_type" in g_node.grounding_info:
                                signature = g_node.grounding_info["lean_type"]
                                signature = signature.replace("\n", " ").strip()
                                prompt_context += f"  Type: `{signature}`\n"
                        else:
                            prompt_context += f"- {g_name} (Standard Mathlib concept)\n"

                    prompt_context += "--/"

                direct_deps_objs = getattr(node, "dependencies", [])
                deps_info_list = []

                for d in direct_deps_objs:
                    d_norm = self._normalize_node_name(d.name)

                    d_code = synthesized_cache.get(d_norm, "")

                    signature = ""
                    if d_code:
                        match = re.search(r"^\s*(def|structure|class|inductive)\s+.*$", d_code, re.MULTILINE)
                        if match:
                            sig_line = match.group(0).strip()
                            if len(sig_line) > 150:
                                sig_line = sig_line[:147] + "..."
                            signature = f": `{sig_line}`"

                    deps_info_list.append(f"- {d.name}{signature}")

                if deps_info_list:
                    direct_deps_str = "\n".join(deps_info_list)
                else:
                    direct_deps_str = "(No direct dependencies)"



                stop_event = threading.Event()
                success_code = None

                current_image = image_path

                if current_image:
                    logging.info(f"  [Multimodal] Node '{node_name_clean}' enabled image-assisted synthesis.")

                if config.CURRENT_DOMAIN == "physics":
                    selected_template = PHYSICS_HEADER_TEMPLATE
                else:
                    selected_template = MATH_HEADER_TEMPLATE


                with concurrent.futures.ThreadPoolExecutor(max_workers=config.CONCURRENT_WORKERS) as executor:
                    futures = []
                    for i in range(config.CONCURRENT_WORKERS):
                        futures.append(executor.submit(
                            self._synthesis_worker,
                            worker_id=i,
                            problem_id=problem_id,
                            node_name=node_name_clean,
                            prompt_context=prompt_context,
                            dep_chunks=dep_chunks,
                            base_imports=selected_template,
                            stop_event=stop_event,
                            direct_deps_str=direct_deps_str,
                            image_path=current_image,
                            original_question=root_node_name,
                            is_root_node=is_root,
                            known_answer=known_answer if is_root else ""
                        ))

                    for future in concurrent.futures.as_completed(futures):
                        result = future.result()
                        if result:
                            success_code = result
                            break

                if success_code:
                    separator = f"-- {'-' * 30}\n-- Node: {node_name_clean}\n-- {'-' * 30}"
                    final_code_pieces.append(f"{separator}\n{success_code}")
                    synthesized_cache[self._normalize_node_name(node_name_clean)] = success_code
                else:
                    logging.error(f"!! [Synthesizer] '{node_name_clean}' final synthesis failed (possibly due to semantic interception or compilation failure).")
                    final_code_pieces.append(f"-- FATAL: {node_name_clean} synthesis failed.")
                    return self._build_final_code_string(final_code_pieces), synthesized_cache

        return self._build_final_code_string(final_code_pieces), synthesized_cache