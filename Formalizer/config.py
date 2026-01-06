# config.py
import os

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
FORMALIZER_DIR = os.path.dirname(os.path.abspath(__file__))
# Lean sandbox path
LEAN_SANDBOX_PATH = os.path.join(BASE_DIR)

USE_LOCAL_SEARCH = False
USE_MULTIMODAL = False

LEANEXPLORE_API_KEY = ""

LEAN_SEARCH_PACKAGES = ["Mathlib"]

LEANSEARCH_DIR = os.path.join(BASE_DIR, 'LeanSearch')

# search.py script path
LEANSEARCH_SCRIPT_PATH = os.path.join(LEANSEARCH_DIR, 'search.py')

# Prompt paths
PROMPTS_DIR = os.path.join(os.path.dirname(__file__), 'prompts')
GROUNDING_PROMPT_FILE = os.path.join(PROMPTS_DIR, 'grounding_reasoner.txt')
EXPANSION_PROMPT_FILE = os.path.join(PROMPTS_DIR, 'expansion_module.txt')
SYNTHESIS_PROMPT_FILE = os.path.join(PROMPTS_DIR, 'synthesis_module.txt')
REFLECTION_PROMPT_FILE = os.path.join(PROMPTS_DIR, 'reflection_module.txt')
BACK_TRANSLATION_PROMPT_FILE = os.path.join(PROMPTS_DIR, 'back_translation.txt')
MERGE_BACK_TRANSLATIONS_PROMPT_FILE = os.path.join(PROMPTS_DIR, 'merge_back_translations.txt')
SEMANTIC_CHECK_PROMPT_FILE = os.path.join(PROMPTS_DIR, 'semantic_check.txt')
MULTIMODAL_SYNTHESIS_PROMPT_FILE = os.path.join(PROMPTS_DIR, 'multimodal_synthesis.txt')

LLM_API_KEY = ""

LLM_BASE_URL = ""

LLM_MODEL_NAME = "gpt-5"
LLM_TEMPERATURE_STRICT = 0.1
LLM_TEMPERATURE_CREATIVE = 0.6

CONCURRENT_WORKERS = 3
ATTEMPTS_PER_WORKER = 16

LEANSEARCH_API_URL = "https://leansearch.net/search"
LEANSEARCH_NUM_RESULTS = 10
LEANSEARCH_TIMEOUT = 30
LEANSEARCH_MAX_RETRIES = 4
LEANSEARCH_RETRY_DELAY = 10


CURRENT_DOMAIN = "math"
