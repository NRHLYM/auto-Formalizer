# Formalizer/modules/external_tools.py

import os
import sys
import threading
import json
import logging
import asyncio
import shutil
import subprocess
from dataclasses import dataclass

try:
    import config
except ImportError:
    print("Error: can't find config.py")
    exit(1)

LEAN_EXPLORE_SDK_AVAILABLE = False
try:
    from lean_explore.api.client import Client as LeanExploreWebClient
    from lean_explore.local.service import Service as LeanExploreLocalService

    LEAN_EXPLORE_SDK_AVAILABLE = True
except ImportError:
    pass


@dataclass
class LeanSearchResult:
    full_lean_name: str
    informal_description: str | None
    lean_type: str | None = None


class LeanSearchClient:
    """
    LeanExplore
    config: config.SEARCH_NUM_RESULTS, config.USE_LOCAL_SEARCH
    """

    _local_service = None
    _local_lock = threading.Lock()

    def __init__(self):
        self.num_results = getattr(config, 'SEARCH_NUM_RESULTS', 10)
        self.timeout = getattr(config, 'LEANSEARCH_TIMEOUT', 20)

        self.api_key = getattr(config, 'LEANEXPLORE_API_KEY', None)
        self.search_packages = getattr(config, 'LEAN_SEARCH_PACKAGES', ["Mathlib"])

        self.use_local = getattr(config, 'USE_LOCAL_SEARCH', False)

        mode_str = "LOCAL (Offline)" if self.use_local else "REMOTE (Web SDK)"
        logging.info(f"[LeanSearch] mode: {mode_str} | Limit: {self.num_results}")

        if not LEAN_EXPLORE_SDK_AVAILABLE:
            logging.warning("!! can't find 'lean-explore' please run: pip install lean-explore")

    def _extract_fields(self, item) -> LeanSearchResult:
        full_name = "Unknown"
        primary = getattr(item, "primary_declaration", None)
        if primary:
            full_name = getattr(primary, "lean_name", "Unknown")

        desc = getattr(item, "informal_description", None) or getattr(item, "doc_string", None)
        if not desc and primary:
            desc = getattr(primary, "doc_string", None)
        desc = " ".join(desc.strip().split()) if desc else "(No description)"

        lean_type = getattr(item, "statement_text", None) or getattr(item, "display_statement_text", None)
        if not lean_type and primary:
            lean_type = getattr(primary, "statement_text", None)
        if lean_type:
            lean_type = " ".join(lean_type.split())

        return LeanSearchResult(full_lean_name=full_name, informal_description=desc, lean_type=lean_type)

    async def _search_web_async(self, query: str):
        if not self.api_key:
            logging.error("!! [LeanExplore] No API Key.")
            return []

        client = LeanExploreWebClient(api_key=self.api_key, timeout=self.timeout)
        try:
            search_response = await client.search(
                query=query,
                package_filters=self.search_packages
            )

            if isinstance(search_response, list):
                final_results = []
                for resp in search_response:
                    final_results.extend(resp.results)
                return final_results[:self.num_results]
            else:
                return search_response.results[:self.num_results]
        except Exception as e:
            logging.error(f"!! [LeanExplore] (Web) SDK failed: {e}")
            return []

    def _search_web(self, query: str) -> list[LeanSearchResult]:
        if not LEAN_EXPLORE_SDK_AVAILABLE: return []
        logging.debug(f"  [LeanExplore] (Remote) search: '{query}'...")
        try:
            raw_results = asyncio.run(self._search_web_async(query))
            return [self._extract_fields(item) for item in raw_results]
        except Exception as e:
            logging.error(f"!! [LeanExplore] (Remote) Error: {e}")
            return []

    def _ensure_local_service(self):
        if self._local_service is None and LEAN_EXPLORE_SDK_AVAILABLE:
            with self._local_lock:
                if self._local_service is None:
                    try:
                        logging.info("[LeanExplore] (Local) loading...")
                        self._local_service = LeanExploreLocalService()
                        logging.info("[LeanExplore] local service ready.")
                    except Exception as e:
                        logging.error(f"!! [LeanExplore] local initialize failed: {e}")

    def _search_local(self, query: str) -> list[LeanSearchResult]:
        if not LEAN_EXPLORE_SDK_AVAILABLE: return []
        self._ensure_local_service()
        if not self._local_service: return []

        try:
            logging.debug(f"  [LeanExplore] (Local) search: '{query}'...")
            response = self._local_service.search(
                query=query,
                limit=self.num_results,
                selected_packages=self.search_packages
            )
            return [self._extract_fields(item) for item in response.results]
        except Exception as e:
            logging.error(f"!! [LeanExplore] (Local) search error: {e}")
            return []

    def search(self, concept_name: str) -> list[LeanSearchResult]:
        if self.use_local:
            return self._search_local(concept_name)
        else:
            return self._search_web(concept_name)


@dataclass
class LeanCompilationResult:
    status: str
    error_message: str | None = None

class LeanCompilerClient:
    def __init__(self, sandbox_path: str = config.LEAN_SANDBOX_PATH):
        self.sandbox_path = os.path.abspath(sandbox_path)
        self.temp_file_name_base = "Temp"
        self.src_dir = os.path.join(self.sandbox_path, "src")

        try:
            self.lake_executable = self._find_lake_executable()
            self.lean_executable = self._find_lean_executable()
        except FileNotFoundError as e:
            print(f"!! [LeanCompilerClient] Error: {e}")
            raise e

        lakefile_path = os.path.join(self.sandbox_path, "lakefile.lean")
        if not os.path.isdir(self.sandbox_path) or not os.path.isfile(lakefile_path):
             print(f"!! [LeanCompilerClient] warning: Can't find lakefile.lean.")
             print(f"   path: {self.sandbox_path}")


    def _find_lake_executable(self) -> str:
        lake_path = shutil.which("lake")
        if lake_path:
            return lake_path
        try:
            elan_bin_dir_process = subprocess.run(['elan', 'which', 'lake'], capture_output=True, text=True, check=True, encoding='utf-8')
            elan_lake_path = elan_bin_dir_process.stdout.strip()
            if os.path.exists(elan_lake_path):
                 return elan_lake_path
        except (FileNotFoundError, subprocess.CalledProcessError) as e:
             print(f"[LeanCompilerClient] Error: {e}")
             pass


    def _find_lean_executable(self) -> str:
        lean_path = shutil.which("lean")
        if lean_path:
            return lean_path
        try:
            elan_bin_dir_process = subprocess.run(['elan', 'which', 'lean'], capture_output=True, text=True, check=True, encoding='utf-8')
            elan_lean_path = elan_bin_dir_process.stdout.strip()
            if os.path.exists(elan_lean_path):
                 return elan_lean_path

            if hasattr(self, 'lake_executable') and self.lake_executable:
                env_process = subprocess.run([self.lake_executable, 'env'], cwd=self.sandbox_path, capture_output=True, text=True, check=True, encoding='utf-8')
                for line in env_process.stdout.splitlines():
                    if line.startswith("LEAN_SYSROOT="):
                        sysroot = line.split("=", 1)[1].strip('"')
                        elan_lean = os.path.join(sysroot, "bin", "lean")
                        if os.path.exists(elan_lean):
                            return elan_lean
                        break
            else:
                 print("[LeanCompilerClient] warning: can't find lean path through lake env")

        except (FileNotFoundError, subprocess.CalledProcessError) as e:
             print(f"[LeanCompilerClient] error while finding elan lean: {e}")
             pass

        raise FileNotFoundError("Make sure Lean installed correctly")

    def compile_code(self, full_lean_code: str, request_id: str = None) -> LeanCompilationResult:

        if request_id:
            fname = f"{self.temp_file_name_base}_{request_id}.lean"
        else:
            fname = f"{self.temp_file_name_base}.lean"

        temp_file_path = os.path.join(self.src_dir, fname)


        try:
            if not os.path.exists(self.src_dir):
                try:
                    os.makedirs(self.src_dir)
                except OSError as e:
                    return LeanCompilationResult(status="failure", error_message=f"Error: {e}")

            with open(temp_file_path, "w", encoding="utf-8") as f:
                f.write(full_lean_code)

            relative_temp_path = os.path.join("src", fname)
            command = [self.lake_executable, "env", self.lean_executable, relative_temp_path]

            process = subprocess.run(
                command,
                cwd=self.sandbox_path,
                capture_output=True,
                text=True,
                encoding='utf-8',
                check=False,
                timeout=120,
                stdin=subprocess.DEVNULL
            )

            if process.returncode == 0:
                if process.stderr and "warning:" in process.stderr:
                    return LeanCompilationResult(status="success")
                else:
                    return LeanCompilationResult(status="success")
            else:
                error_output = process.stderr if process.stderr else process.stdout

                clean_error = self._clean_error_message(error_output, fname)
                return LeanCompilationResult(status="failure", error_message=clean_error)

        except FileNotFoundError:
            return LeanCompilationResult(status="failure", error_message="can't find lake or lean executable")
        except subprocess.TimeoutExpired:
            return LeanCompilationResult(status="failure", error_message="compile timeout.")
        except Exception as e:
            return LeanCompilationResult(status="failure", error_message=f"Unexpected error: {e}")
        finally:
            if os.path.exists(temp_file_path):
                try:
                    os.remove(temp_file_path)
                except OSError:
                    pass

    def _clean_error_message(self, raw_error: str, current_filename: str) -> str:
        if not raw_error:
            return "Unknown compile error"

        lines = raw_error.strip().split('\n')
        error_lines = []
        keep_line = False

        target_prefixes = (current_filename, os.path.join("src", current_filename))

        for line in lines:
            stripped_line = line.strip()

            if stripped_line.startswith(target_prefixes) and ".lean:" in stripped_line:
                keep_line = True

            if stripped_line.startswith(
                    ("ELAN=", "LAKE=", "LEAN=", "PATH=", "DYLD_LIBRARY_PATH=", "info:", "[", "Build", "Compiling",
                     "Linking", "trace:")):
                continue

            if keep_line or "error:" in stripped_line or "warning:" in stripped_line:
                if stripped_line or (error_lines and error_lines[-1].strip()):
                    error_lines.append(line)

        clean_error = "\n".join(error_lines).strip()

        if not clean_error:
            filtered_raw_lines = [line for line in lines if not line.strip().startswith(
                ("ELAN=", "LAKE=", "LEAN=", "PATH=", "DYLD_LIBRARY_PATH="))]
            return "\n".join(filtered_raw_lines[:15]).strip()

        return "\n".join(line for line in clean_error.splitlines() if line.strip())