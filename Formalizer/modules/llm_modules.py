"""
Formalizer/modules/llm_modules.py

"""

import time
import ast
import re
from dataclasses import dataclass
import os
import traceback
import logging
import base64
import mimetypes

try:
    import config
except ImportError:
    print("Can't find config.py")
    exit(1)

try:
    from openai import OpenAI, APIConnectionError, RateLimitError, APIError, APIStatusError
    if not config.LLM_API_KEY or config.LLM_API_KEY == "YOUR_API_KEY_HERE":
         print("!! Warning: LLM_API_KEY not correctly set in config.py.")

    print(f"[LLMModules] Initializing real OpenAI client...")
    print(f"[LLMModules] Base URL: {config.LLM_BASE_URL}")
    client = OpenAI(
        api_key=config.LLM_API_KEY,
        base_url=config.LLM_BASE_URL
    )
except ImportError:
    print("Error: 'openai' library not installed.")
    print("Please run 'pip install openai' to install it.")
    exit(1)
except Exception as e:
    print(f"!! [LLMModules] Error initializing OpenAI client: {e}")
    exit(1)


@dataclass
class GroundingResult:
    """Encapsulates the output of grounding reasoner"""
    is_found: bool
    definitions: list[str] = None


def _clean_llm_code_output(response: str, mode: str = "lean") -> str:
    """
    General cleaning function.
    [Important] For compatibility with old code logic, this function always returns string (str) regardless of mode.

    :return:
        - mode="lean": Cleaned code text
        - mode="list": String representation of list, like "['A', 'B']"
        - mode="json": JSON string, like "{...}"
    """
    if not response:
        if mode == "list": return "['NO_MATCH']"
        if mode == "json": return "{}"
        return ""

    cleaned = response.strip()

    # Mode A: List cleaning (target: return "['Item1', 'Item2']")
    if mode == "list":
        upper_cleaned = cleaned.upper()

        # 1. [Entry interception] Rejection words
        if "NO_MATCH" in upper_cleaned:
            return "['NO_MATCH']"
        if cleaned.lower() in ["none", "null", "no dependency", "no dependencies"]:
            return "['NO_MATCH']"

        final_item = None

        # 2. [Critical Fix] Prioritize extracting Markdown code blocks
        search_source = cleaned
        match_code = re.search(r"```(?:python|json)?\s*([\s\S]*?)\s*```", cleaned, re.DOTALL)
        if match_code:
            search_source = match_code.group(1).strip()

        # 3. Search for [...] within locked range
        candidates = []

        # Strategy A: search_source itself (if already a clean list string)
        candidates.append(search_source)

        # Strategy B: Regex extract [...]
        match_brackets = re.search(r"(\[.*\])", search_source, re.DOTALL)
        if match_brackets:
            candidates.append(match_brackets.group(1))

        # Try to parse
        for text in candidates:
            try:
                res = ast.literal_eval(text)
                if isinstance(res, list):
                    if len(res) > 0:
                        return str([str(x).strip() for x in res])
                    else:
                        return "[]"
            except:
                pass

            # Try JSON parsing
            try:
                res = json.loads(text)
                if isinstance(res, list):
                    return str([str(x).strip() for x in res])
            except:
                pass

        if "\n" not in search_source and len(search_source) < 100:
            clean_single = re.sub(r"^[\d\-\*\.]+\s+", "", search_source).strip()
            if clean_single and "no " not in clean_single.lower():
                return str([clean_single])

        # 4.2 Multi-line extraction
        lines = search_source.split('\n')
        extracted = []
        for line in lines:
            line = line.strip()
            if not line: continue
            if line.lower().startswith(("here", "sure", "output", "extracted")): continue

            clean_line = re.sub(r"^[\d\-\*\.]+\s+", "", line).strip()
            if clean_line.startswith('`') and clean_line.endswith('`'):
                clean_line = clean_line[1:-1]

            if clean_line and len(clean_line) < 80:
                extracted.append(clean_line)

        if extracted:
            return str(extracted)

        # 5. No other option, return NO_MATCH
        return "['NO_MATCH']"

    # Mode B: JSON cleaning (target: return "{...}")
    elif mode == "json":
        match = re.search(r"(\{.*\})", cleaned, re.DOTALL)
        if match:
            return match.group(1)

        return cleaned

    # Mode C: Lean code cleaning (return str)
    else:  # mode == "lean"
        # 1. Extract Markdown
        match_lean = re.search(r"```lean\s*([\s\S]*?)\s*```", cleaned, re.DOTALL)
        if match_lean:
            cleaned = match_lean.group(1).strip()
        else:
            match_python = re.search(r"```python\s*([\s\S]*?)\s*```", cleaned, re.DOTALL)
            if match_python:
                cleaned = match_python.group(1).strip()
            else:
                match_plain = re.search(r"```\s*([\s\S]*?)\s*```", cleaned, re.DOTALL)
                if match_plain:
                    cleaned = match_plain.group(1).strip()
                    if cleaned.startswith("python"): cleaned = cleaned[6:].strip()

        if cleaned.startswith('`') and cleaned.endswith('`'):
            cleaned = cleaned[1:-1]

        # 2. Truncation logic
        stop_markers = ["-- [Dep]", "--[Dep]", "import Mathlib"]
        lines = cleaned.split('\n')
        valid_lines = []

        strict_stop_markers = [
            "-- [Dep]",
            "--[Dep]",
            "-- Dependency Context",
            "-- End of Dependency"
        ]

        for i, line in enumerate(lines):
            line_stripped = line.strip()
            should_cut = False


            if not should_cut:
                if line_stripped in strict_stop_markers:
                    logging.debug(f"  [Cleaner] Detected separator marker, truncating: '{line_stripped}'")
                    should_cut = True

            if should_cut:
                break

            valid_lines.append(line)

        return "\n".join(valid_lines).strip()


def _encode_image(image_path: str) -> str:
    """Read image and convert to base64 encoded string"""
    if not image_path or not os.path.exists(image_path):
        return None
    try:
        with open(image_path, "rb") as image_file:
            return base64.b64encode(image_file.read()).decode('utf-8')
    except Exception as e:
        logging.error(f"!! Cannot read image {image_path}: {e}")
        return None

class LLMModules:
    """
    Encapsulates all LLM calls
    """
    def __init__(self):
        print(f"[LLMModules] Initializing...")
        print(f"[LLMModules] Model: {config.LLM_MODEL_NAME}")

        # 1. Load all Prompt templates during initialization
        try:
            self.grounding_prompt_template = self._smart_load(config.GROUNDING_PROMPT_FILE)
            self.expansion_prompt_template = self._smart_load(config.EXPANSION_PROMPT_FILE)
            self.synthesis_prompt_template = self._smart_load(config.SYNTHESIS_PROMPT_FILE)
            self.reflection_prompt_template = self._smart_load(config.REFLECTION_PROMPT_FILE)
            self.back_translation_prompt_template = self._smart_load(config.BACK_TRANSLATION_PROMPT_FILE)
            self.merge_back_translations_prompt_template = self._smart_load(config.MERGE_BACK_TRANSLATIONS_PROMPT_FILE)
            self.semantic_check_prompt_template = self._smart_load(config.SEMANTIC_CHECK_PROMPT_FILE)
            self.multimodal_synthesis_prompt_template = self._smart_load(config.MULTIMODAL_SYNTHESIS_PROMPT_FILE)

            print("[LLMModules] All Prompt templates loaded successfully.")
        except FileNotFoundError as e:
            print(f"Error: Prompt file not found. {e}")
            print(f"Please ensure prompts/ directory and .txt files exist in {config.FORMALIZER_DIR}.")
            exit(1)
        except AttributeError as e:
             print(f"Error: config.py may be missing Prompt file path definitions. {e}")
             exit(1)

    def _smart_load(self, default_path: str) -> str:
        """
        Smart loading function:
        1. Check if config.CURRENT_DOMAIN is physics
        2. If yes, try to find the _physics.txt file with the same name
        3. If physics version found, load it preferentially; otherwise fallback to load default_path
        """
        if not default_path: return ""

        final_path = default_path

        # If physics mode, try to construct physics version path
        if config.CURRENT_DOMAIN == "physics":
            base, ext = os.path.splitext(default_path)
            physics_path = f"{base}_physics{ext}"

            if os.path.exists(physics_path):
                logging.info(f"  ✨ Hit physics Prompt: {os.path.basename(physics_path)}")
                final_path = physics_path
            else:
                 logging.debug(f"  ⚠️ Physics version {os.path.basename(physics_path)} not found, fallback to default version.")

        try:
            with open(final_path, 'r', encoding='utf-8') as f:
                return f.read()
        except FileNotFoundError:
            print(f"!! Error: Cannot find Prompt file: {final_path}")
            return ""
        except Exception as e:
            print(f"!! Error reading Prompt: {e}")
            return ""


    def _call_llm_api(self, prompt: str, temperature: float = None, image_path: str = None) -> str:
        if temperature is None:
            temperature = getattr(config, 'LLM_TEMPERATURE_STRICT', 0.1)

        use_image = (image_path is not None)
        user_content = []
        user_content.append({"type": "text", "text": prompt})

        # Image processing logic
        if use_image:
            base64_image = _encode_image(image_path)
            if base64_image:
                mime_type, _ = mimetypes.guess_type(image_path)
                if not mime_type: mime_type = "image/png"
                user_content.append({
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime_type};base64,{base64_image}"}
                })

        # Log printing fix
        if use_image:
            # Multimodal log
            try:
                import json
                import copy
                log_payload = copy.deepcopy(user_content)
                for item in log_payload:
                    if item.get("type") == "image_url":
                        url = item["image_url"]["url"]
                        if "base64," in url:
                            header, data = url.split("base64,")
                            item["image_url"]["url"] = f"{header}base64,{data[:20]}...[TRUNCATED]"
                logging.debug(f"--- [LLM Request Payload (Multimodal)] ---\n{json.dumps(log_payload, ensure_ascii=False, indent=2)}")
            except: pass
        else:
            # Pure text log (Grounding goes here)
            logging.debug(f"--- [LLM Request Payload (Text)] ---\n{prompt}")

        try:
            final_content = user_content if use_image else prompt
            chat_completion = client.chat.completions.create(
                messages=[
                    {"role": "system", "content": "You are an AI assistant expert in Lean 4 and Mathlib."},
                    {"role": "user", "content": final_content}
                ],
                model=config.LLM_MODEL_NAME,
                temperature=temperature,
            )
            response = chat_completion.choices[0].message.content
            return response.strip() if response else ""
        except Exception as e:
            logging.error(f"!! LLM API Error: {e}")
            return ""

    def run_multimodal_synthesis(self, original_text: str, image_path: str) -> str:
        """
        Multimodal preprocessing: Fuse image information (labels, geometric relationships) into text problem.
        """
        if not image_path:
            return original_text

        prompt = self.multimodal_synthesis_prompt_template.format(
            question=original_text
        )

        logging.debug(f"  [Multimodal Synthesis] Fusing image information...")

        response = self._call_llm_api(prompt, image_path=image_path)

        cleaned = response.strip()

        if cleaned.startswith('"') and cleaned.endswith('"'):
            cleaned = cleaned[1:-1]

        return cleaned

    def run_grounding_reasoner(self, concept_name: str, candidates: list, image_path: str = None) -> GroundingResult:
        """
        [Modified version] Use structured Block format to display candidates, including Type and Desc.
        """
        # [Optimization] Only take top 15 to prevent Token explosion
        top_candidates = candidates[:15]

        candidates_formatted = []
        for i, c in enumerate(top_candidates):
            item_str = f"### [{i + 1}] Candidate: {c.full_lean_name}\n"

            # [New] Explicitly show Type Signature
            if c.lean_type:
                clean_type = c.lean_type[:300] + "..." if len(c.lean_type) > 300 else c.lean_type
                item_str += f"   Type: `{clean_type}`\n"

            # Show description
            desc = c.informal_description or '(No description)'
            if len(desc) > 200:
                desc = desc[:197] + "..."
            item_str += f"   Desc: {desc}"

            candidates_formatted.append(item_str)

        candidates_text = "\n\n".join(candidates_formatted)

        if not candidates_text:
            candidates_text = "(No search results found)"

        prompt = self.grounding_prompt_template.format(
            concept_name=concept_name,
            candidates_text=candidates_text
        )

        response = self._call_llm_api(prompt, image_path=image_path)
        cleaned_response = _clean_llm_code_output(response,mode="list")

        if "NO_MATCH" in cleaned_response:
            return GroundingResult(is_found=False, definitions=[])

        try:
            content_to_parse = cleaned_response.replace("FOUND:", "").strip()

            if (content_to_parse.startswith("'") and content_to_parse.endswith("'")) or \
                    (content_to_parse.startswith('"') and content_to_parse.endswith('"')):
                content_to_parse = content_to_parse[1:-1]

            if content_to_parse.startswith("[") and content_to_parse.endswith("]"):
                parsed = ast.literal_eval(content_to_parse)
                if isinstance(parsed, list) and len(parsed) > 0:
                    # Force only take the first one!
                    return GroundingResult(is_found=True, definitions=[str(parsed[0]).strip()])

            final_name = content_to_parse.strip()
            if final_name:
                return GroundingResult(is_found=True, definitions=[final_name])

        except Exception as e:
            logging.warning(f"  [LLM Reasoner] Parse error: {e}")
            pass

        if "," in cleaned_response:
            first_def = cleaned_response.split(',')[0].strip()
            return GroundingResult(is_found=True, definitions=[first_def])

        if " " not in cleaned_response and len(cleaned_response) > 0:
            return GroundingResult(is_found=True, definitions=[cleaned_response])

        logging.warning(f"  [LLM Reasoner] Warning: Cannot parse response: '{cleaned_response}'")
        return GroundingResult(is_found=False, definitions=[])

    def run_expansion_module(self, concept_name: str, image_path: str = None) -> list[str]:
        """
        LLM plays the "decomposer" role.
        """
        prompt = self.expansion_prompt_template.format(concept_name=concept_name)

        response = self._call_llm_api(prompt, image_path=image_path)

        cleaned_response = _clean_llm_code_output(response,mode="list")
        try:
            result_list = ast.literal_eval(cleaned_response)
            if isinstance(result_list, list):
                return [str(item).strip() for item in result_list if str(item).strip()]
        except (ValueError, SyntaxError) as e:
            logging.warning(f"!! LLM Expander Warning: Cannot parse response. Error: {e}")
            pass
        return []

    def run_synthesis_module(self, target_name: str, dependency_context: str, image_path: str = None, direct_dependency_list="") -> str:
        prompt = self.synthesis_prompt_template.format(
            dependency_context=dependency_context,
            target_name=target_name,
            direct_dependency_list=direct_dependency_list
        )
        logging.debug(f"  [Synthesizer] Generating '{target_name}'...")

        creative_temp = getattr(config, 'LLM_TEMPERATURE_CREATIVE', 0.1)

        response = self._call_llm_api(prompt, temperature=creative_temp, image_path=image_path)

        return _clean_llm_code_output(response,mode="lean")

    def run_reflection_module(self, target_name: str, dependency_context: str, failed_code: str,
                              error_message: str) -> str:
        """
        LLM plays the "code corrector" role.
        """
        cleaned_error = error_message.split("error:", 1)[-1].strip()
        max_error_len = 500
        if len(cleaned_error) > max_error_len:
            cleaned_error = cleaned_error[:max_error_len] + "\n... (error message too long, truncated)"

        prompt = self.reflection_prompt_template.format(
            dependency_context=dependency_context,
            target_name=target_name,
            failed_code=failed_code,
            error_message=cleaned_error
        )

        logging.debug(f"  [LLM Reflector] Running Prompt (correcting '{target_name}')...")

        response = self._call_llm_api(prompt)
        cleaned_response = _clean_llm_code_output(response,mode="lean")

        return cleaned_response

    def run_back_translation(self, node_name: str, code_chunk: str, nl_context: str) -> str:
        if not nl_context:
            nl_context = "(No dependencies)"

        prompt = self.back_translation_prompt_template.format(
            node_name=node_name,
            code_chunk=code_chunk,
            nl_context=nl_context
        )
        response = self._call_llm_api(prompt)
        return response.strip()

    def run_merge_back_translations(self, segments: dict[str, str]) -> str:
        segments_text = "\n".join(
            f"--- Segment: {name} ---\n{description}\n"
            for name, description in segments.items()
        )

        prompt = self.merge_back_translations_prompt_template.format(
            segments_text=segments_text
        )
        response = self._call_llm_api(prompt)
        return response.strip()

    def run_semantic_check(self, original_nl: str, back_translated_nl: str, image_path: str = None) -> str:

        prompt = self.semantic_check_prompt_template.format(
            original_problem=original_nl,
            back_translated_problem=back_translated_nl
        )

        response = self._call_llm_api(prompt, image_path=image_path)

        cleaned_response = _clean_llm_code_output(response,mode="json")

        if not cleaned_response.startswith("{") or not cleaned_response.endswith("}"):
            logging.warning(f"!! [LLM ASCC] Warning: Response is not JSON.")
            logging.debug(f"   Original response: {cleaned_response}")
            return """
            {
                "consistency_level": "level_3",
                "discrepancies": ["ASCC module returned invalid JSON object."],
                "recommendations": []
            }
            """

        return cleaned_response