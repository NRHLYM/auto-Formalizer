"""
Formalizer/main.py
"""

import sys
import os
import json
import argparse
import traceback
import logging
import concurrent.futures
import threading
import time
from datetime import datetime

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

try:
    from stage1_planner import GoTPlanner
    from stage2_synthesizer import GoTSynthesizer
    from stage3_alignment import SemanticAlignmentModule
    from modules.data_structures import ConceptualGraph
    from modules.logger_setup import setup_global_logging, setup_task_logger, close_task_logger
    import config
except ImportError as e:
    print(f"Error: Cannot import necessary modules. {e}")
    exit(1)

_file_lock = threading.Lock()
_counter_lock = threading.Lock()

def save_individual_result(output_dir, index, code, status_report):
    """Save Lean code and JSON report"""
    lean_filename = os.path.join(output_dir, f"problem_{index}.lean")
    try:
        with open(lean_filename, "w", encoding="utf-8") as f:
            f.write(code)
    except IOError: pass

    meta_filename = os.path.join(output_dir, f"problem_{index}_report.json")
    try:
        with open(meta_filename, "w", encoding="utf-8") as f:
            json.dump(status_report, f, indent=2, ensure_ascii=False)
    except: pass


def process_single_problem(entry: dict, output_dir: str, image_root_dir: str = None) -> dict:
    idx = entry.get("index", "unknown")
    question = entry.get("question", "")
    category = entry.get("category", "Unknown")
    image_file = entry.get("image")
    ground_truth_answer = entry.get("answer", "")

    # 1. Open task log
    task_log_file = os.path.join(output_dir, f"problem_{idx}.log")
    log_handler = setup_task_logger(task_log_file)

    # 2. Path resolution
    real_image_path = None
    if image_file and image_root_dir:
        potential_path = os.path.join(image_root_dir, image_file)
        if os.path.exists(potential_path):
            real_image_path = potential_path
            logging.debug(f"[Image] Found associated image: {real_image_path}")
        else:
            logging.warning(f"[Image] ⚠️ Image file not found: {potential_path}")

    # [Critical] Decide whether to enable image based on global config
    gen_image_path = real_image_path if config.USE_MULTIMODAL else None
    check_image_path = real_image_path

    logging.info(f"🚀 [Start] P{idx} ({category}) ...")

    # Debug log header
    logging.debug(f"{'='*60}")
    logging.debug(f" TASK: Problem {idx}")
    logging.debug(f" MULTIMODAL: {config.USE_MULTIMODAL}")
    logging.debug(f" IMAGE PATH: {real_image_path}")
    logging.debug(f"{'='*60}\n")

    result_summary = {
        "index": id,
        "question": question,
        "status": "failed",
        "compilation_passed": False,
        "semantic_passed": False,
        "error": None,
        "consistency_level": "N/A",
        "generated_code": ""
    }

    try:
        logging.debug(f"\n{'-'*20}\n 🧩 [Stage 1] Decomposition \n{'-'*20}")

        graph_checkpoint_path = os.path.join(output_dir, f"problem_{idx}_graph_checkpoint.json")

        graph = None

        if os.path.exists(graph_checkpoint_path):
            logging.info(f"📂 [Cache] Found dependency graph cache: {os.path.basename(graph_checkpoint_path)}")
            try:
                with open(graph_checkpoint_path, "r", encoding="utf-8") as f:
                    json_str = f.read()

                graph = ConceptualGraph.from_json(json_str)
                logging.info(f"⏭️ [Skip] Successfully loaded dependency graph, skipping Stage 1 (Planner)!")
                logging.info(f"    Root node: {graph.root.name} | Node count: {len(graph.nodes)}")

            except Exception as e:
                logging.warning(f"⚠️ [Cache] Cache loading failed ({e}), will re-run Stage 1.")
                graph = None

        if graph is None:
            logging.debug(f"\n{'-' * 20}\n 🧩 [Stage 1] Decomposition \n{'-' * 20}")
            try:
                graph = planner.run(question, image_path=gen_image_path)

                with open(graph_checkpoint_path, "w", encoding="utf-8") as f:
                    f.write(graph.to_json())
                logging.info(f"💾 [Save] Dependency graph saved to: {os.path.basename(graph_checkpoint_path)}")

            except Exception as e:
                logging.error(f"Stage 1 failed: {e}")
                return result_summary

        # --- Stage 2 ---
        logging.debug(f"\n{'-'*20}\n 🔨 [Stage 2] Synthesis & Verification \n{'-'*20}")
        final_lean_code, synthesized_cache = run(
            graph,
            image_path=None,
            known_answer=ground_truth_answer,
            problem_id=idx
        )
        result_summary["generated_code"] = final_lean_code

        if "-- FATAL:" in final_lean_code:
            logging.warning(f"❌ [P{idx}] Stage 2 synthesis failed.")
            result_summary["error"] = "Stage 2 Synthesis Failed"
            result_summary["compilation_passed"] = False
            logging.debug(f"Fatal Error Detail:\n{final_lean_code}")
            save_individual_result(output_dir, idx, final_lean_code, result_summary)
            return result_summary

        result_summary["compilation_passed"] = True

        # --- Stage 3 ---
        logging.debug(f"\n{'-'*20}\n ⚖️ [Stage 3] Semantic Alignment \n{'-'*20}")

        is_consistent, report = run(
            question,
            synthesized_cache,
            graph,
            image_path=check_image_path
        )

        consistency_level = report.get("consistency_level", "level_3")
        result_summary["consistency_level"] = consistency_level
        result_summary["ascc_report"] = report

        if is_consistent:
            result_summary["status"] = "success"
            result_summary["semantic_passed"] = True
            logging.info(f"✅ [Finish] P{idx} passed perfectly! (Level: {consistency_level})")
        else:
            result_summary["status"] = "inconsistent"
            result_summary["semantic_passed"] = False
            logging.info(f"⚠️ [Finish] P{idx} compiled but semantically inconsistent (Level: {consistency_level})")

        save_individual_result(output_dir, idx, final_lean_code, result_summary)

    except Exception as e:
        err_msg = traceback.format_exc()
        logging.error(f"!! [P{idx}] Processing exception: {e}")
        logging.debug(f"Detailed stack:\n{err_msg}")
        result_summary["status"] = "error"
        result_summary["error"] = str(e)

    finally:
        close_task_logger(log_handler)

    return result_summary


def main():
    parser = argparse.ArgumentParser(description="Physics Auto-Formalizer")
    parser.add_argument("--input", type=str, default="data.jsonl", help="Input data file")
    parser.add_argument("--output_dir", type=str, default=None, help="Specify output directory")
    parser.add_argument("--limit", type=int, default=-1, help="Run only first N tasks")
    parser.add_argument("--multimodal", action="store_true", help="Enable multimodal")
    parser.add_argument("--workers", type=int, default=1, help="Number of concurrent problems")
    parser.add_argument("--domain", type=str, default="math", choices=["math", "physics"])

    args = parser.parse_args()

    if args.multimodal:
        config.USE_MULTIMODAL = True

    config.CURRENT_DOMAIN = args.domain

    if config.CURRENT_DOMAIN == "physics":
        # Physics mode: Must include PhysLean, while keeping Mathlib (physics depends on math)
        config.LEAN_SEARCH_PACKAGES = ["Mathlib", "PhysLean"]
    else:
        # Math mode: By default only search Mathlib
        config.LEAN_SEARCH_PACKAGES = ["Mathlib"]

    # 1. Directory setup
    if args.output_dir:
        run_output_dir = args.output_dir
    else:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        run_output_dir = os.path.join(config.BASE_DIR, "batch_results", timestamp)

    os.makedirs(run_output_dir, exist_ok=True)

    setup_global_logging()
    logging.info(f"[BatchRunner] Output directory: {run_output_dir}")
    if config.USE_MULTIMODAL:
        logging.info("[BatchRunner] Mode: Multimodal (Text + Image)")
    else:
        logging.info("[BatchRunner] Mode: Text Only")

    # 2. Read data
    if not os.path.exists(args.input):
        logging.error(f"Error: Input file not found {args.input}")
        return

    input_abs_path = os.path.abspath(args.input)
    input_dir = os.path.dirname(input_abs_path)
    image_search_path = os.path.join(input_dir, "image")

    if config.USE_MULTIMODAL:
        if os.path.isdir(image_search_path):
            logging.info(f"[BatchRunner] Image directory located: {image_search_path}")
        else:
            logging.warning(f"[BatchRunner] ⚠️ Image directory not found: {image_search_path}, please check the path!")

    all_tasks = []
    with open(args.input, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                try:
                    all_tasks.append(json.loads(line))
                except:
                    pass

    if args.limit > 0:
        all_tasks = all_tasks[:args.limit]

    summary_file = os.path.join(run_output_dir, "summary.jsonl")
    finished_indices = set()

    stats = {
        "compiled": 0,
        "semantic": 0
    }

    if os.path.exists(summary_file):
        logging.info(f"[Resume] Scanning summary.jsonl (counting progress)...")
        try:
            with open(summary_file, "r", encoding="utf-8") as f:
                content = f.read()
            if "}{" in content:
                content = content.replace("}{", "}\n{")

            for line in content.splitlines():
                line = line.strip()
                if not line: continue
                try:
                    if line.startswith("{'") and line.endswith("'}"):
                        line = line.replace("'", '"')
                    d = json.loads(line)
                    idx = d.get("index")
                    if idx is not None:
                        finished_indices.add(str(idx))

                        if d.get("compilation_passed", False):
                            stats["compiled"] += 1
                        if d.get("semantic_passed", False):
                            stats["semantic"] += 1
                except:
                    pass
        except Exception as e:
            logging.error(f"⚠️ Error reading summary.jsonl: {e}")

        logging.info(f"[Resume] Detected {len(finished_indices)} completed tasks.")
        logging.info(f"[Resume] Historical stats -> 🔨 Compiled: {stats['compiled']} | ✅ Passed: {stats['semantic']}")

    total_tasks = len(all_tasks)

    def thread_safe_process(item):
        i, entry = item
        current_idx_str = str(entry.get("index"))

        threading.current_thread().name = f"Thread-P{current_idx_str}"

        # 1. Check if skip
        if current_idx_str in finished_indices:
            return

        current_display_idx = i + 1

        try:
            # 2. Run core logic (no lock)
            res = process_single_problem(entry, run_output_dir, image_search_path)

            # 3. Lock for file writing and stats update
            with _file_lock:
                with open(summary_file, "a", encoding="utf-8") as f_out:
                    f_out.write(json.dumps(res, ensure_ascii=False) + "\n")
                    f_out.flush()

            with _counter_lock:
                if res["compilation_passed"]: stats["compiled"] += 1
                if res["semantic_passed"]: stats["semantic"] += 1

                logging.info(
                    f"📊 [Progress] P{current_idx_str} completed | Total compiled: {stats['compiled']} | Total passed: {stats['semantic']}")
                logging.info("-" * 40)

        except Exception as e:
            logging.error(f"!! [Thread Error] P{current_idx_str}: {e}")

    tasks_to_run = list(enumerate(all_tasks))
    logging.info(f"🚀 Starting concurrent mode: {args.workers} Workers standing by...")

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
            futures = [executor.submit(thread_safe_process, item) for item in tasks_to_run]

            for future in concurrent.futures.as_completed(futures):
                try:
                    future.result()
                except KeyboardInterrupt:
                    logging.warning("\n🛑 [User Exit] User triggered interrupt, stopping thread pool...")
                    executor.shutdown(wait=False, cancel_futures=True)
                    break
                except Exception as e:
                    logging.error(f"Worker Exception: {e}")

    except KeyboardInterrupt:
        logging.warning("\n🛑 [User Exit] Main thread interrupted.")

    logging.info(f"🎉 Run completed.")


if __name__ == "__main__":
    main()