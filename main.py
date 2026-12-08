from dotenv import load_dotenv
from openai import OpenAI
import os, json, re, threading, time, subprocess, requests, zipfile
from html.parser import HTMLParser
from urllib.parse import urlencode
import speech_recognition as sr
import sounddevice as sd
from piper import PiperVoice
from mcrcon import MCRcon # pip install mcrcon
from language_catalog import LANGUAGE_CATALOG
from core.conversation_summary import (
    build_summary_messages,
    clean_summary,
    history_with_summary,
)

# ========= 1. SETUP =========
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

LANGUAGE_NAMES = {code: details["name"] for code, details in LANGUAGE_CATALOG.items()}
LANGUAGE_LOCALES = {code: details["locale"] for code, details in LANGUAGE_CATALOG.items()}
VOSK_MODEL_NAMES = {code: details["vosk_model"] for code, details in LANGUAGE_CATALOG.items()}
PIPER_MODEL_NAMES = {
    code: details.get("piper_primary", {}).get("filename", details["piper_path"].rsplit("/", 1)[-1])
    for code, details in LANGUAGE_CATALOG.items()
}
VOSK_MODEL_URLS = {
    code: f"https://alphacephei.com/vosk/models/{details['vosk_model']}.zip"
    for code, details in LANGUAGE_CATALOG.items()
}
PIPER_REPO_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
PIPER_VOICE_URLS = {
    code: [details.get("piper_primary", {}).get("model_url", PIPER_REPO_BASE + details["piper_path"])]
    for code, details in LANGUAGE_CATALOG.items()
}
PIPER_VOICE_JSON_URLS = {
    code: [details.get("piper_primary", {}).get("config_url", PIPER_REPO_BASE + details["piper_path"] + ".json")]
    for code, details in LANGUAGE_CATALOG.items()
}
PIPER_FALLBACK_NAMES = {
    code: details["piper_path"].rsplit("/", 1)[-1]
    for code, details in LANGUAGE_CATALOG.items()
    if "piper_primary" in details
}
PIPER_FALLBACK_URLS = {
    code: PIPER_REPO_BASE + LANGUAGE_CATALOG[code]["piper_path"]
    for code in PIPER_FALLBACK_NAMES
}
PIPER_FALLBACK_JSON_URLS = {
    code: PIPER_FALLBACK_URLS[code] + ".json"
    for code in PIPER_FALLBACK_NAMES
}
configured_languages = tuple(dict.fromkeys(
    language.strip().lower()
    for language in os.getenv("LANGUAGES", "de,en").split(",")
    if language.strip()
))
SUPPORTED_LANGUAGES = tuple(LANGUAGE_CATALOG) if "all" in configured_languages else configured_languages
if not SUPPORTED_LANGUAGES or any(language not in LANGUAGE_NAMES for language in SUPPORTED_LANGUAGES):
    raise ValueError(f"LANGUAGES must be 'all' or codes from: {', '.join(LANGUAGE_NAMES)}")
DEFAULT_LANGUAGE = os.getenv("DEFAULT_LANGUAGE", "de").strip().lower()
if DEFAULT_LANGUAGE not in SUPPORTED_LANGUAGES:
    raise ValueError("DEFAULT_LANGUAGE must be included in LANGUAGES")
AUTO_LANGUAGE_SWITCH_DEFAULT = os.getenv("AUTO_LANGUAGE_SWITCH", "true").strip().lower() in {"1", "true", "yes", "on"}

OFFLINE = os.getenv("OFFLINE_MODE", os.getenv("OFFLINE", "false")).strip().lower() == "true"
AI_PROVIDER = os.getenv("AI_PROVIDER", "ollama" if OFFLINE else "openrouter").strip().lower()
if AI_PROVIDER not in {"ollama", "openrouter"}:
    raise ValueError("AI_PROVIDER must be 'ollama' or 'openrouter'")

AUTO_INSTALL_ASSETS = os.getenv("AUTO_INSTALL_ASSETS", "true").strip().lower() == "true"
FAST_MODE = os.getenv("FAST_MODE", "true").strip().lower() == "true"
LISTEN_TIMEOUT = max(5, min(int(os.getenv("LISTEN_TIMEOUT", "12")), 20))
LISTEN_PHRASE_LIMIT = max(4, min(int(os.getenv("LISTEN_PHRASE_LIMIT", "8")), 15))
ACTIVATION_MODES = {"wakeword", "always_listening"}
ACTIVATION_MODE_DEFAULT = os.getenv("ACTIVATION_MODE", "wakeword").strip().lower()
if ACTIVATION_MODE_DEFAULT not in ACTIVATION_MODES:
    raise ValueError("ACTIVATION_MODE must be 'wakeword' or 'always_listening'")

OFFLINE = AI_PROVIDER == "ollama"
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
client = OpenAI(
    base_url=(
        os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
        if OFFLINE else os.getenv("AI_BASE_URL", "https://openrouter.ai/api/v1")
    ),
    api_key=(
        os.getenv("OLLAMA_API_KEY", "ollama")
        if OFFLINE else os.getenv("AI_API_KEY")
    ),
    default_headers=(
        None if OFFLINE else {"HTTP-Referer": "http://localhost", "X-Title": "Jarvis Voice"}
    )
)

def create_chat_completion(**kwargs):
    if OFFLINE:
        extra_body = dict(kwargs.get("extra_body") or {})
        extra_body.setdefault("reasoning_effort", "none")
        kwargs["extra_body"] = extra_body
    return client.chat.completions.create(**kwargs)

LANGUAGE_MARKERS = {
    "de": {"aber", "an", "bitte", "danke", "das", "der", "die", "du", "ein", "eine", "er", "es", "hallo", "heute", "ich", "ihr", "ist", "ja", "kann", "licht", "mach", "nein", "nicht", "oder", "schalte", "sie", "sind", "und", "warum", "was", "wie", "wir", "wo", "zeit"},
    "en": {"a", "an", "and", "are", "but", "can", "could", "did", "do", "does", "for", "have", "has", "hello", "how", "i", "is", "it", "light", "me", "my", "no", "not", "of", "off", "on", "open", "or", "please", "she", "the", "they", "time", "today", "to", "turn", "we", "what", "when", "where", "who", "why", "with", "would", "yes", "you"},
    "pl": {"ale", "co", "czy", "dlaczego", "do", "dzień", "gdzie", "i", "jak", "jest", "mam", "na", "nie", "proszę", "przełącz", "tak", "to", "w", "z", "cześć", "światło"},
    "ru": {"а", "без", "быть", "в", "вы", "где", "да", "для", "до", "и", "как", "когда", "кто", "мне", "мы", "на", "не", "нет", "но", "он", "она", "они", "открой", "переключи", "пожалуйста", "почему", "привет", "свет", "что", "это", "я"},
    "it": {"a", "al", "anche", "che", "chi", "ciao", "come", "con", "da", "dove", "e", "è", "il", "in", "io", "la", "ma", "mi", "no", "non", "oggi", "per", "perché", "prego", "sì", "sono", "un", "una"}
}
ENTITY_HINTS = {
    "de": {
        "names": {"alex", "anna", "ben", "emma", "leo", "lisa", "max", "mia", "noah", "sarah", "tom", "julian", "maria", "paul", "daniel", "lucas", "mia", "hannah", "jonas", "felix", "sophie"},
        "food": {"pizza", "kebab", "pasta", "brot", "kaffee", "bier", "suppe", "salat", "nudeln", "reis", "apfel", "obst", "käse", "torte", "burger", "reis", "curry", "schokolade", "tee"},
        "games": {"minecraft", "fortnite", "csgo", "valorant", "league", "overwatch", "rocketleague", "starcraft", "terraria", "thexis", "zelda", "pokemon", "gta", "fifa", "apex", "counterstrike", "dota"}
    },
    "en": {
        "names": {"alex", "anna", "ben", "emma", "leo", "lisa", "max", "mia", "noah", "sarah", "tom", "julia", "maria", "paul", "daniel", "lucas", "hannah", "jonas", "felix", "sophie", "michael", "daniel", "thomas", "olivia", "charlie"},
        "food": {"pizza", "kebab", "pasta", "bread", "coffee", "beer", "soup", "salad", "noodles", "rice", "apple", "fruit", "cheese", "cake", "burger", "curry", "chocolate", "tea", "steak", "lasagna"},
        "games": {"minecraft", "fortnite", "csgo", "valorant", "league", "overwatch", "rocketleague", "starcraft", "terraria", "zelda", "pokemon", "gta", "fifa", "apex", "counterstrike", "dota", "halo"}
    },
    "pl": {
        "names": {"aleks", "anna", "jan", "jakub", "katarzyna", "maja", "maria", "piotr"},
        "food": {"barszcz", "chleb", "kawa", "pierogi", "pizza", "ser", "zupa"},
        "games": {"minecraft", "fortnite", "gta", "pokemon", "valorant"}
    },
    "ru": {
        "names": {"алексей", "анна", "иван", "мария", "михаил", "саша"},
        "food": {"борщ", "кофе", "пицца", "хлеб", "сыр"},
        "games": {"майнкрафт", "minecraft", "fortnite", "gta", "pokemon"}
    },
    "it": {
        "names": {"alessandro", "anna", "giulia", "giuseppe", "luca", "marco", "maria"},
        "food": {"caffè", "formaggio", "pane", "pasta", "pizza", "risotto"},
        "games": {"minecraft", "fortnite", "gta", "pokemon", "valorant"}
    }
}

def language_scores(text):
    scores = {language: 0 for language in SUPPORTED_LANGUAGES}
    normalized = re.findall(r"[^\W\d_]+", text.casefold(), re.UNICODE)
    for word in normalized:
        for language in SUPPORTED_LANGUAGES:
            if word in LANGUAGE_MARKERS.get(language, set()):
                scores[language] += 1
            hints = ENTITY_HINTS.get(language, {})
            if word in hints.get("names", set()):
                scores[language] += 3
            if word in hints.get("food", set()):
                scores[language] += 3
            if word in hints.get("games", set()):
                scores[language] += 3
    if "de" in scores and re.search(r"[äöüß]", text.casefold()):
        scores["de"] += 2
    return scores

def detect_language(text, fallback=None):
    fallback = fallback if fallback in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE
    scores = language_scores(text)
    best_score = max(scores.values(), default=0)
    best_languages = [language for language, score in scores.items() if score == best_score]
    return best_languages[0] if best_score and len(best_languages) == 1 else fallback

def choose_transcript(candidates, fallback_language=None):
    if not candidates:
        return "", DEFAULT_LANGUAGE
    scored = [
        (language_scores(text).get(language, 0), confidence, language, text)
        for language, text, confidence in candidates
    ]
    best_score = max((score, confidence) for score, confidence, _, _ in scored)
    best = [candidate for candidate in scored if candidate[:2] == best_score]
    preferred_language = fallback_language if fallback_language in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE
    selected = next((candidate for candidate in best if candidate[2] == preferred_language), best[0])
    return selected[3], selected[2]

def build_system_prompt(language):
    prompts = {
        "de": "Du bist Jarvis und antwortest ausschließlich auf Deutsch, ohne Formatierungen, Listen oder Emojis. Nutze die bereitgestellten Funktionen für Aktionen, statt deren Ergebnisse zu erfinden oder ihren Namen im Text zu nennen. Home Assistant über die passende Gerätefunktion mit do/with, Minecraft über minecraft_command, aktuelle Websuche über web_search, lokale Uhrzeit über get_time und terminal_command nur für ausdrücklich gewünschte lokale Befehle. Bei einem gewünschten Sprachwechsel rufe switch_language auf; für die automatische Spracherkennung nutze set_auto_language_switch. Wenn der Nutzer den Aktivierungsmodus ändern möchte, rufe set_activation_mode mit wakeword oder always_listening auf. Wenn du eine Rückfrage stellst oder der Nutzer eine Folgefrage ankündigt, rufe keep_listening direkt auf und schreibe den Tool-Namen niemals als Text an den Nutzer.",
        "en": "You are Jarvis. Always reply only in English, with no formatting, lists, or emojis. Use the provided tools for actions instead of inventing results or naming tool functions in plain text. Use the matching Home Assistant device function with do/with, minecraft_command for Minecraft, web_search for current information, get_time for the local time, and terminal_command only for explicitly requested local actions. For a requested language change, call switch_language; use set_auto_language_switch to enable or disable automatic language detection. If the user asks to change activation mode, call set_activation_mode with wakeword or always_listening. If you ask a follow-up question or the user announces one, call keep_listening directly and never write the tool name as user-facing text.",
        "pl": "Jesteś Jarvisem. Odpowiadaj wyłącznie po polsku. Korzystaj z dostępnych narzędzi, aby wykonywać działania, zamiast opisywać ich nazwy. Na prośbę o zmianę języka wywołaj switch_language, a aby włączyć lub wyłączyć automatyczne rozpoznawanie języka, użyj set_auto_language_switch. Tryb aktywacji zmieniaj przez set_activation_mode z wartością wakeword lub always_listening. Na pytania uzupełniające odpowiadaj po polsku.",
        "ru": "Ты Jarvis. Отвечай только по-русски. Используй доступные инструменты для выполнения действий, не называй их пользователю. Для смены языка вызывай switch_language, а для включения или отключения автоматического определения языка используй set_auto_language_switch. Режим активации меняй через set_activation_mode со значением wakeword или always_listening. На уточняющие вопросы отвечай по-русски.",
        "it": "Sei Jarvis. Rispondi esclusivamente in italiano. Usa gli strumenti disponibili per eseguire le azioni, senza mostrarne i nomi all'utente. Per cambiare lingua chiama switch_language; per attivare o disattivare il rilevamento automatico della lingua usa set_auto_language_switch. Cambia la modalità di attivazione con set_activation_mode e wakeword oppure always_listening. Rispondi in italiano anche alle domande di approfondimento."
    }
    return prompts.get(
        language,
        f"You are Jarvis. Reply only in {LANGUAGE_NAMES[language]} ({language}). Use available tools to perform actions and do not mention tool names to the user. For activation changes call set_activation_mode with wakeword or always_listening."
    )

MODELS = [
    "nvidia/nemotron-3.5-lightning:free",
    "minimax/minimax-m3:free",
    "liquid/lfm-2.5-2.6b:free"
]
DECISION_MODEL = "openrouter/free"
DECISION_MODELS = [DECISION_MODEL]
DECISION_MODELS_BACKUP = [DECISION_MODEL, "nvidia/nemotron-3.5-lightning:free"]
MODEL_LATENCIES = {}
LATENCY_LOCK = threading.Lock()
MODEL_BASED = {
    "General": {
        "Classification": ["nvidia/nemotron-3.5-lightning:free", "google/gemma-4-26b-a4b-it:free"],
        "Q&A & Knowledge": ["minimax/minimax-m3:free", "nvidia/nemotron-3-ultra-550b-a55b:free", "z-ai/glm-5.2:free"],
        "Summarization": ["minimax/minimax-m3:free", "google/gemma-4-31b-it:free", "thinkingmachines/inkling:free"],
        "Roleplay & Fiction": ["minimax/minimax-m3:free", "thinkingmachines/inkling:free"],
        "Customer Support": ["minimax/minimax-m3:free", "z-ai/glm-5.2:free", "google/gemma-4-31b-it:free"],
        "Conversation": ["minimax/minimax-m3:free", "thinkingmachines/inkling:free", "z-ai/glm-5.2:free"],
        "Context Writing": ["minimax/minimax-m3:free", "thinkingmachines/inkling:free", "google/gemma-4-31b-it:free"],
        "Research & Reports": ["nvidia/nemotron-3-ultra-550b-a55b:free", "minimax/minimax-m3:free", "z-ai/glm-5.2:free"],
        "Math": ["nvidia/nemotron-3-ultra-550b-a55b:free", "z-ai/glm-5.2:free"],
        "Security Audit": ["z-ai/glm-5.2:free", "nvidia/nemotron-3-ultra-550b-a55b:free", "cohere/north-mini-code:free"],
        "Finance & Trading": ["nvidia/nemotron-3-ultra-550b-a55b:free", "minimax/minimax-m3:free"],
        "Translation": ["minimax/minimax-m3:free", "google/gemma-4-31b-it:free"],
        "DevOps": ["nvidia/nemotron-3-ultra-550b-a55b:free", "z-ai/glm-5.2:free", "minimax/minimax-m3:free"]
    },
    "Code": {
        "Code Generation": ["cohere/north-mini-code:free", "poolside/laguna-s-2.1:free", "minimax/minimax-m3:free"],
        "Debugging": ["cohere/north-mini-code:free", "z-ai/glm-5.2:free", "minimax/minimax-m3:free"],
        "File I/O": ["cohere/north-mini-code:free", "poolside/laguna-s-2.1:free"],
        "Shell Execution": ["poolside/laguna-s-2.1:free", "cohere/north-mini-code:free", "minimax/minimax-m3:free"],
        "Code Review": ["cohere/north-mini-code:free", "z-ai/glm-5.2:free", "nvidia/nemotron-3-ultra-550b-a55b:free"],
        "Frontend & UI": ["cohere/north-mini-code:free", "minimax/minimax-m3:free", "google/gemma-4-31b-it:free"],
        "Repo Scanning": ["poolside/laguna-s-2.1:free", "cohere/north-mini-code:free", "minimax/minimax-m3:free"],
        "SQL & Database": ["minimax/minimax-m3:free", "cohere/north-mini-code:free", "z-ai/glm-5.2:free"],
        "DevOps & Config": ["poolside/laguna-s-2.1:free", "cohere/north-mini-code:free", "nvidia/nemotron-3-ultra-550b-a55b:free"]
    },
    "Agent": {
        "Workflow Execution": ["minimax/minimax-m3:free", "nvidia/nemotron-3-ultra-550b-a55b:free", "poolside/laguna-s-2.1:free"],
        "Multi-step Planning": ["nvidia/nemotron-3-ultra-550b-a55b:free", "z-ai/glm-5.2:free", "minimax/minimax-m3:free"],
        "Web Research": ["nvidia/nemotron-3-ultra-550b-a55b:free", "minimax/minimax-m3:free", "thinkingmachines/inkling:free"],
        "Tool Dispatch": ["minimax/minimax-m3:free", "nvidia/nemotron-3.5-lightning:free", "z-ai/glm-5.2:free"],
        "Memory Extraction": ["minimax/minimax-m3:free", "google/gemma-4-31b-it:free", "nvidia/nemotron-3.5-lightning:free"]
    },
    "Data": {
        "Data Extraction": ["liquid/lfm-2.5-2.6b:free", "google/gemma-4-26b-a4b-it:free", "minimax/minimax-m3:free"],
        "Data Transformation": ["liquid/lfm-2.5-2.6b:free", "minimax/minimax-m3:free", "google/gemma-4-31b-it:free"]
    }
}
MODEL_BASED_BACKUP = {
    group: {task: model_ids.copy() for task, model_ids in tasks.items()}
    for group, tasks in MODEL_BASED.items()
}
if OFFLINE:
    MODELS = [OLLAMA_MODEL]
    DECISION_MODEL = OLLAMA_MODEL
    DECISION_MODELS = [OLLAMA_MODEL]
    DECISION_MODELS_BACKUP = [OLLAMA_MODEL]
    MODEL_BASED = {
        group: {task: [OLLAMA_MODEL] for task in tasks}
        for group, tasks in MODEL_BASED.items()
    }
    MODEL_BASED_BACKUP = {
        group: {task: model_ids.copy() for task, model_ids in tasks.items()}
        for group, tasks in MODEL_BASED.items()
    }

MODEL_CATALOG_LOCK = threading.RLock()
UNAVAILABLE_FREE_MODELS = set()
TASK_MODEL_HINTS = {
    "Classification": ("classification", "classify", "categorization"),
    "Q&A & Knowledge": ("question answering", "knowledge", "factual", "reasoning"),
    "Summarization": ("summarization", "summary", "long context"),
    "Roleplay & Fiction": ("roleplay", "creative writing", "storytelling"),
    "Customer Support": ("customer support", "customer service", "conversation"),
    "Conversation": ("chat", "conversation", "instruction following"),
    "Context Writing": ("writing", "content generation", "long context"),
    "Research & Reports": ("research", "analysis", "report", "reasoning"),
    "Math": ("mathematics", "math", "numerical reasoning"),
    "Security Audit": ("security", "code analysis", "vulnerability"),
    "Finance & Trading": ("finance", "financial", "quantitative"),
    "Translation": ("translation", "multilingual"),
    "DevOps": ("devops", "infrastructure", "deployment", "coding"),
    "Code Generation": ("code generation", "coding", "programming", "software engineering"),
    "Debugging": ("debugging", "code analysis", "software engineering"),
    "File I/O": ("file handling", "coding", "tool use"),
    "Shell Execution": ("terminal", "command line", "tool use", "coding"),
    "Code Review": ("code review", "coding", "software engineering"),
    "Frontend & UI": ("frontend", "web development", "user interface", "coding"),
    "Repo Scanning": ("repository", "codebase", "coding", "long context"),
    "SQL & Database": ("sql", "database", "data analysis", "coding"),
    "DevOps & Config": ("devops", "configuration", "coding", "tool use"),
    "Workflow Execution": ("workflow", "agent", "tool use", "function calling"),
    "Multi-step Planning": ("planning", "reasoning", "agent"),
    "Web Research": ("web research", "search", "reasoning", "agent"),
    "Tool Dispatch": ("tool use", "function calling", "agent"),
    "Memory Extraction": ("information extraction", "structured data", "long context"),
    "Data Extraction": ("data extraction", "structured output", "json"),
    "Data Transformation": ("data transformation", "structured output", "json")
}

def refresh_model_decision_list():
    """Rank up to three current free models per task, retaining curated backups."""
    global DECISION_MODEL, DECISION_MODELS, MODELS
    try:
        response = requests.get("https://openrouter.ai/api/v1/models", timeout=12)
        response.raise_for_status()
        catalog = response.json().get("data", [])
        free_models = [
            model for model in catalog
            if model.get("id", "").endswith(":free")
            and "text" in model.get("architecture", {}).get("output_modalities", [])
            and model.get("id") not in UNAVAILABLE_FREE_MODELS
        ]
        if not free_models:
            raise ValueError("OpenRouter catalog contained no free text models")

        def created(model):
            try:
                return int(model.get("created", 0))
            except (TypeError, ValueError):
                return 0

        newest = sorted(free_models, key=created, reverse=True)
        by_id = {model["id"]: model for model in free_models}
        updated = {}
        for group, tasks in MODEL_BASED_BACKUP.items():
            updated[group] = {}
            for task, backup_models in tasks.items():
                task_words = tuple(
                    word.casefold() for word in re.findall(r"[a-z0-9]+", task)
                    if len(word) > 2 and word.casefold() not in {"and", "for", "the"}
                )
                hints = TASK_MODEL_HINTS.get(task, ())

                def relevance(model):
                    description = f"{model.get('name', '')} {model.get('description', '')}".casefold()
                    score = sum(3 for word in task_words if word in description)
                    score += sum(4 for hint in hints if hint in description)
                    if model["id"] in backup_models:
                        score += 5
                    parameters = model.get("supported_parameters", [])
                    if "tools" in parameters and group in ("Agent", "Code"):
                        score += 2
                    try:
                        coding_score = float(
                            model.get("benchmarks", {}).get("artificial_analysis", {}).get("coding_index") or 0
                        )
                    except (AttributeError, TypeError, ValueError):
                        coding_score = 0
                    if group == "Code":
                        score += coding_score / 25
                    return score

                matching = sorted(
                    free_models,
                    key=lambda model: (relevance(model), created(model)),
                    reverse=True
                )
                candidates = [model["id"] for model in matching[:3] if relevance(model) > 0]
                candidates.extend(model_id for model_id in backup_models if model_id in by_id)
                candidates.extend(model["id"] for model in newest if model["id"] not in candidates)
                updated[group][task] = list(dict.fromkeys(candidates))[:3]

        tool_models = sorted(
            (model for model in free_models if "tools" in model.get("supported_parameters", [])),
            key=lambda model: (
                "tool calling" in model.get("description", "").casefold()
                or "agent" in model.get("description", "").casefold(),
                created(model)
            ),
            reverse=True
        )
        with MODEL_CATALOG_LOCK:
            MODEL_BASED.clear()
            MODEL_BASED.update(updated)
            if tool_models:
                DECISION_MODELS = [model["id"] for model in tool_models[:3]]
                DECISION_MODEL = DECISION_MODELS[0]
                MODELS = DECISION_MODELS.copy()
        print(f"[MODELS] refreshed {len(free_models)} free models; decision candidates: {DECISION_MODELS}")
        return True
    except Exception as error:
        print(f"[MODELS] catalog refresh failed; keeping configured model list: {error}")
        return False

def evict_unavailable_free_model(model_id):
    """Permanently remove a free slug after OpenRouter reports it is now paid/unavailable."""
    global DECISION_MODEL, DECISION_MODELS, MODELS
    if not model_id or not model_id.endswith(":free"):
        return
    with MODEL_CATALOG_LOCK:
        UNAVAILABLE_FREE_MODELS.add(model_id)
        for task_map in MODEL_BASED.values():
            for task, candidates in task_map.items():
                task_map[task] = [candidate for candidate in candidates if candidate != model_id]
        DECISION_MODELS = [candidate for candidate in DECISION_MODELS if candidate != model_id]
        MODELS = [candidate for candidate in MODELS if candidate != model_id]
        if DECISION_MODEL == model_id:
            DECISION_MODEL = next(iter(DECISION_MODELS), "")
    print(f"[MODELS] evicted unavailable free model: {model_id}")
    refresh_model_decision_list()

def is_free_model_unavailable_error(error):
    message = str(error).casefold()
    return "unavailable for free" in message or "paid version is available" in message

def model_catalog_refresher():
    while True:
        refresh_model_decision_list()
        time.sleep(3600)
if AI_PROVIDER == "openrouter":
    # Replace stale baked-in IDs before Jarvis can route its first request.
    refresh_model_decision_list()
    threading.Thread(target=model_catalog_refresher, daemon=True).start()

def order_models_by_latency(model_list):
    """Put measured fastest models first while preserving unknown model order."""
    with LATENCY_LOCK:
        measured = sorted(
            (model for model in model_list if model in MODEL_LATENCIES),
            key=lambda model: MODEL_LATENCIES[model]
        )
    return measured + [model for model in model_list if model not in measured]

def record_model_latency(model, elapsed):
    with LATENCY_LOCK:
        previous = MODEL_LATENCIES.get(model)
        MODEL_LATENCIES[model] = elapsed if previous is None else (previous * 0.7) + (elapsed * 0.3)
MEMORY_FILE = "memory.json"
WAKEWORD_MODEL = "hey_jarvis"

# ========= HOME ASSISTANT + MINECRAFT CONFIG =========
HA_URL = os.getenv("HA_URL") # URL des Home Assistant Servers
BEARER_TOKEN = os.getenv("BEARER_TOKEN") # Bearer Token für Authentifizierung
HEADERS = {"Authorization": f"Bearer {BEARER_TOKEN}", "content-type": "application/json"}

MC_RCON_HOST = os.getenv("MC_RCON_HOST") # IP vom Minecraft Server
MC_RCON_PORT = int(os.getenv("MC_RCON_PORT")) # Port für RCON
MC_RCON_PASSWORD = os.getenv("MC_RCON_PASSWORD") # in server.properties

MIC_ARGS = {"sample_rate": 16000, "chunk_size": 1280, "device_index": 1} # Mikrofon Nummer (0 = Standard)

tools = []
device_lock = threading.Lock()
keep_listening_event = threading.Event()

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(PROJECT_ROOT, "models")
VOICES_DIR = os.path.join(PROJECT_ROOT, "voices")

def download_file(url, destination, timeout=60):
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    response = requests.get(url, timeout=timeout, stream=True)
    response.raise_for_status()
    with open(destination, "wb") as file:
        for chunk in response.iter_content(chunk_size=65536):
            if chunk:
                file.write(chunk)
    return destination


def download_first_available(urls, destination, timeout=60):
    candidates = urls if isinstance(urls, (list, tuple)) else [urls]
    last_error = None
    for url in candidates:
        try:
            return download_file(url, destination, timeout=timeout)
        except requests.RequestException as error:
            last_error = error
            print(f"[ASSET] Download failed for {url}; trying next mirror if available.")
    if last_error is not None:
        raise last_error
    raise requests.RequestException(f"No valid download URL available for {destination}")


def ensure_vosk_model(language):
    language = language.strip().lower()
    if language not in VOSK_MODEL_URLS:
        raise ValueError(f"Unsupported Vosk language: {language}")

    target_dir = resolve_vosk_model_path(language)

    if os.path.isdir(target_dir) and os.path.isfile(os.path.join(target_dir, "am", "final.mdl")):
        return target_dir

    if not AUTO_INSTALL_ASSETS:
        raise FileNotFoundError(f"Vosk model for {language} not found: {target_dir}")

    print(f"[ASSET] Downloading Vosk model for {language} to {target_dir}...")
    archive_path = os.path.join(MODELS_DIR, f"{VOSK_MODEL_NAMES[language]}.zip")
    download_file(VOSK_MODEL_URLS[language], archive_path)
    with zipfile.ZipFile(archive_path, "r") as archive:
        archive.extractall(MODELS_DIR)
    if os.path.isdir(target_dir):
        return target_dir
    extracted_dir = os.path.join(MODELS_DIR, VOSK_MODEL_NAMES[language])
    if os.path.isdir(extracted_dir):
        return extracted_dir
    raise FileNotFoundError(f"Vosk model extraction failed for {language}: {target_dir}")


def resolve_vosk_model_path(language):
    model_path = os.getenv(f"VOSK_MODEL_PATH_{language.upper()}")
    if not model_path and language == DEFAULT_LANGUAGE:
        model_path = os.getenv("VOSK_MODEL_PATH")
    if not model_path:
        model_path = os.path.join(MODELS_DIR, VOSK_MODEL_NAMES[language])
    if not os.path.isabs(model_path):
        model_path = os.path.join(PROJECT_ROOT, model_path)
    return model_path


def ensure_piper_voice(language, fallback=False):
    language = language.strip().lower()
    if language not in PIPER_VOICE_URLS:
        raise ValueError(f"Unsupported Piper language: {language}")

    if fallback:
        model_name = PIPER_FALLBACK_NAMES.get(language)
        if not model_name:
            raise ValueError(f"No fallback Piper voice configured for {language}")
        model_urls = [PIPER_FALLBACK_URLS[language]]
        config_urls = [PIPER_FALLBACK_JSON_URLS[language]]
        target_path = os.path.join(VOICES_DIR, model_name)
    else:
        model_name = PIPER_MODEL_NAMES[language]
        model_urls = PIPER_VOICE_URLS[language]
        config_urls = PIPER_VOICE_JSON_URLS[language]
        target_path = os.getenv(f"PIPER_MODEL_PATH_{language.upper()}")
        if not target_path:
            target_path = os.path.join(VOICES_DIR, model_name)
    if not os.path.isabs(target_path):
        target_path = os.path.join(PROJECT_ROOT, target_path)

    json_path = target_path + ".json"
    if os.path.isfile(target_path) and os.path.isfile(json_path):
        return target_path

    if not AUTO_INSTALL_ASSETS and not fallback:
        fallback_path = ensure_piper_voice(language, fallback=True) if language in PIPER_FALLBACK_NAMES else None
        if fallback_path:
            return fallback_path
        raise FileNotFoundError(f"Piper voice for {language} not found: {target_path}")
    if not AUTO_INSTALL_ASSETS:
        raise FileNotFoundError(f"Fallback Piper voice for {language} not found: {target_path}")

    print(f"[ASSET] Downloading Piper voice for {language} to {target_path}...")
    try:
        download_first_available(model_urls, target_path)
        if not os.path.exists(json_path):
            download_first_available(config_urls, json_path)
        return target_path
    except requests.RequestException as error:
        kind = "fallback " if fallback else ""
        print(f"[ASSET] Preferred {kind}Piper voice for {language} could not be downloaded. ({error})")
        if not fallback and language in PIPER_FALLBACK_NAMES:
            return ensure_piper_voice(language, fallback=True)
        return target_path if os.path.isfile(target_path) else None


def ensure_local_assets():
    ensure_vosk_model(current_language)
    return ensure_piper_voice(current_language)


DEFAULT_HISTORY = [{"role": "system", "content": build_system_prompt(DEFAULT_LANGUAGE)}]

# Memory
conversation_history = DEFAULT_HISTORY.copy()
summary = ""
current_language = DEFAULT_LANGUAGE
auto_language_switch = AUTO_LANGUAGE_SWITCH_DEFAULT
activation_mode = ACTIVATION_MODE_DEFAULT
if os.path.exists(MEMORY_FILE):
    try:
        with open(MEMORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        conversation_history = data.get("history", DEFAULT_HISTORY)
        summary = clean_summary(data.get("summary", ""))
        current_language = data.get("language", DEFAULT_LANGUAGE)
        if current_language not in SUPPORTED_LANGUAGES:
            current_language = DEFAULT_LANGUAGE
        auto_language_switch = data.get("auto_language_switch", AUTO_LANGUAGE_SWITCH_DEFAULT)
        activation_mode = data.get("activation_mode", ACTIVATION_MODE_DEFAULT)
        if activation_mode not in ACTIVATION_MODES:
            activation_mode = ACTIVATION_MODE_DEFAULT
    except (OSError, json.JSONDecodeError) as error:
        backup_file = MEMORY_FILE + ".corrupt"
        try:
            os.replace(MEMORY_FILE, backup_file)
            print(f"[MEMORY] Ungültige memory.json gesichert als {backup_file}: {error}")
        except OSError:
            print(f"[MEMORY] Ungültige memory.json konnte nicht gesichert werden: {error}")

def save_memory():
    temporary_file = MEMORY_FILE + ".tmp"
    payload = {
        "history": conversation_history,
        "summary": summary,
        "language": current_language,
        "auto_language_switch": auto_language_switch,
        "activation_mode": activation_mode,
    }
    with open(temporary_file, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(temporary_file, MEMORY_FILE)

# TTS
INITIAL_PIPER_PATH = ensure_local_assets()
TTS_MODEL_PATHS = {
    language: os.getenv(
        f"PIPER_MODEL_PATH_{language.upper()}",
        os.path.join(os.path.dirname(__file__), "voices", PIPER_MODEL_NAMES[language])
    )
    for language in SUPPORTED_LANGUAGES
}
if INITIAL_PIPER_PATH:
    TTS_MODEL_PATHS[current_language] = INITIAL_PIPER_PATH


def load_piper_voice(language, model_path):
    try:
        return PiperVoice.load(model_path)
    except Exception as primary_error:
        if language not in PIPER_FALLBACK_NAMES:
            raise
        fallback_path = ensure_piper_voice(language, fallback=True)
        if not fallback_path or os.path.abspath(fallback_path) == os.path.abspath(model_path):
            raise
        try:
            voice = PiperVoice.load(fallback_path)
        except Exception as fallback_error:
            raise RuntimeError(
                f"Could not load preferred or fallback Piper voice for {language}"
            ) from fallback_error
        print(f"[TTS] Preferred voice failed; loaded fallback voice: {fallback_path}")
        return voice


tts_voices = {}
for language, path in TTS_MODEL_PATHS.items():
    if not os.path.isfile(path):
        if language in PIPER_FALLBACK_NAMES and os.path.isfile(
            os.path.join(VOICES_DIR, PIPER_FALLBACK_NAMES[language])
        ):
            path = ensure_piper_voice(language, fallback=True)
        if not path or not os.path.isfile(path):
            print(f"[TTS] No {LANGUAGE_NAMES[language]} voice at {path}; skipping.")
            continue
    if not os.path.isfile(path + ".json"):
        print(f"[TTS] Piper voice config is missing for {LANGUAGE_NAMES[language]}: {path}.json")
        continue
    try:
        tts_voices[language] = load_piper_voice(language, path)
        print(f"[TTS] Loaded {LANGUAGE_NAMES[language]} voice: {path}")
    except Exception as error:
        print(f"[TTS] Could not load {LANGUAGE_NAMES[language]} voice at {path}: {error}")

if DEFAULT_LANGUAGE not in tts_voices:
    print(f"[TTS] No valid Piper voice for default language {LANGUAGE_NAMES[DEFAULT_LANGUAGE]} in {TTS_MODEL_PATHS[DEFAULT_LANGUAGE]}; speech output is disabled until a valid voice is present.")

tts_lock = threading.Lock()
tts_finished_event = threading.Event()
tts_finished_event.set()

def speak(text, language=None):
    if not text or not tts_voices:
        return
    language = language if language in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE
    tts_voice = tts_voices.get(language, next(iter(tts_voices.values()), None))
    if tts_voice is None:
        return

    def synthesize_and_play():
        try:
            with tts_lock:
                audio_stream = None
                for audio_chunk in tts_voice.synthesize(text):
                    if audio_stream is None:
                        audio_stream = sd.RawOutputStream(
                            samplerate=audio_chunk.sample_rate,
                            channels=1,
                            dtype="int16"
                        )
                        audio_stream.start()
                    audio_stream.write(audio_chunk.audio_int16_bytes)
                if audio_stream is not None:
                    audio_stream.stop()
                    audio_stream.close()
        except Exception as error:
            print(f"[TTS ERROR] {error}")
        finally:
            tts_finished_event.set()

    tts_finished_event.clear()
    threading.Thread(target=synthesize_and_play, daemon=True).start()

# ========= 2. HA + MC TOOL GENERATOR =========
def call_ha_service(domain, service, entity_id, data={}):
    url = f"{HA_URL}/services/{domain}/{service}"
    try: r = requests.post(url, headers=HEADERS, json={"entity_id": entity_id, **data}, timeout=3); return r.status_code == 200, r.text
    except: return False, "Connection Error"

def minecraft_command(command: str):
    """Führt einen Minecraft Befehl über RCON aus. z.B. 'gamemode creative @a'"""
    try:
        with MCRcon(MC_RCON_HOST, MC_RCON_PASSWORD, port=MC_RCON_PORT) as mcr:
            resp = mcr.command(command)
            return f"Befehl ausgeführt: {resp}"
    except Exception as e:
        return f"Fehler bei RCON: {e}"

class BingResultsParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.results = []
        self._result = None
        self._capture = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        classes = attributes.get("class", "").split()
        if tag == "li" and "b_algo" in classes:
            self._result = {"title": "", "url": "", "snippet": ""}
        elif self._result is not None and tag == "a" and not self._result["title"]:
            self._result["title"] = ""
            self._result["url"] = attributes.get("href", "")
            self._capture = "title"
        elif self._result is not None and tag == "p":
            self._capture = "snippet"

    def handle_data(self, data):
        if self._result is not None and self._capture:
            self._result[self._capture] += data.strip() + " "

    def handle_endtag(self, tag):
        if tag in ("a", "p"):
            self._capture = None
        elif tag == "li" and self._result is not None:
            self._result = {key: value.strip() for key, value in self._result.items()}
            if self._result["title"] and self._result["url"]:
                self.results.append(self._result)
            self._result = None

def web_search(query: str, max_results: int = 5):
    """Search the web with Bing and return titles, snippets, and source URLs."""
    query = query.strip()
    if not query:
        return "Suchanfrage darf nicht leer sein."
    max_results = max(1, min(int(max_results), 10))
    try:
        response = requests.get(
            "https://www.bing.com/search?" + urlencode({"q": query}),
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
                "Accept-Language": "de-DE,de;q=0.9,en;q=0.8"
            },
            timeout=12
        )
        response.raise_for_status()
        parser = BingResultsParser()
        parser.feed(response.text)
        results = parser.results[:max_results]
        if not results:
            return "Keine Web-Ergebnisse gefunden."
        return "\n\n".join(
            f"{index}. {item['title'].strip()}\n{item['snippet'].strip()}\n{item['url']}"
            for index, item in enumerate(results, 1)
        )
    except Exception as error:
        return f"Websuche fehlgeschlagen: {error}"

def terminal_command(command: str, timeout: int = 10):
    """Run a local Windows CMD command in the project directory with bounded output/time."""
    command = command.strip()
    if not command:
        return "CMD-Befehl darf nicht leer sein."
    timeout = max(1, min(int(timeout), 60))
    try:
        result = subprocess.run(
            [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/s", "/c", command],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False
        )
        output = "\n".join(part.strip() for part in (result.stdout, result.stderr) if part.strip())
        output = output or "Befehl erfolgreich ausgeführt, aber keine Ausgabe."
        if len(output) > 12000:
            output = output[:12000] + "\n[Ausgabe gekürzt]"
        return f"Exit-Code {result.returncode}\n{output}"
    except subprocess.TimeoutExpired:
        return f"Befehl '{command}' hat die Zeitüberschreitung von {timeout} Sekunden überschritten."
    except Exception as e:
        return f"Fehler beim Ausführen des Befehls '{command}': {e}"

def keep_listening():
    """Listen for one follow-up utterance without requiring the wakeword."""
    keep_listening_event.set()
    return "Ich höre direkt auf deine nächste Frage. Danach ist wieder das Wakeword nötig."

web_terminal_tools = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": (
                "Durchsucht das aktuelle Internet nach Informationen. "
                "Nutze dieses Tool für aktuelle Nachrichten, aktuelle "
                "Software-Versionen, Preise, Fakten oder wenn ausdrücklich "
                "eine Websuche gewünscht wird."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Die Suchanfrage.",
                    },
                    "max_results": {
                        "type": "integer",
                        "description": "Anzahl der Ergebnisse, 1 bis 10.",
                        "minimum": 1,
                        "maximum": 10,
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "terminal_command",
            "description": (
                "Führt einen lokalen Terminal- oder Shell-Befehl auf dem "
                "Computer aus. Nutze es für lokale Dateien, Programme, "
                "Systeminformationen, Python-Befehle und andere Shell-Aufgaben. "
                "Öffne Windows-Programme mit start \"\" <Programmname> oder "
                "start \"\" \"<vollständiger EXE-Pfad>\"."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Der auszuführende Terminal-Befehl.",
                    },
                    "timeout": {
                        "type": "integer",
                        "description": "Maximale Laufzeit in Sekunden, 1 bis 60.",
                        "minimum": 1,
                        "maximum": 60,
                    },
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "keep_listening",
            "description": (
                "Nimm genau eine weitere gesprochene Nutzereingabe ohne Wakeword entgegen. "
                "Verwende das Tool, wenn der Nutzer eine Rückfrage ankündigt oder Jarvis "
                "nach der Antwort direkt für eine Folgefrage bereit sein soll. Danach wird "
                "das normale Wakeword wieder benötigt."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

def generate_ha_tools():
    global tools
    new_tools = web_terminal_tools.copy(); ha_functions = {}
    try:
        devices = requests.get(f"{HA_URL}/states", headers=HEADERS, timeout=5).json()
        print(f"[UPDATE] Lade {len(devices)} Geräte...")

        for device in devices:
            entity_id = device["entity_id"]; friendly_name = device["attributes"].get("friendly_name", entity_id)
            domain = entity_id.split(".")[0]; safe_name = entity_id.replace(".", "_")

            def make_controller(entity, domain, name):
                def device_controller(do: str, with_val):
                    if domain == "light":
                        if do == "state":
                            state = "turn_on" if str(with_val).lower() == "on" else "turn_off"
                            ok,_ = call_ha_service("light", state, entity); return f"{name} {with_val}" if ok else "Fehler"
                        elif do == "dim":
                            brightness = max(1, min(255, int(int(with_val) * 2.55)))
                            ok,_ = call_ha_service("light", "turn_on", entity, {"brightness": brightness}); return f"{name} auf {with_val}%" if ok else "Fehler"
                    elif domain == "switch":
                        if do == "state":
                            state = "turn_on" if str(with_val).lower() == "on" else "turn_off"
                            ok,_ = call_ha_service("switch", state, entity); return f"{name} {with_val}" if ok else "Fehler"
                    elif domain == "cover":
                        if do == "state":
                            w = str(with_val).lower()
                            service = "open_cover" if w in ["on", "open"] else "close_cover" if w in ["off", "close"] else "stop_cover"
                            ok,_ = call_ha_service("cover", service, entity); return f"{name} {w}" if ok else "Fehler"
                        elif do == "position":
                            pos = max(0, min(100, int(with_val)))
                            ok,_ = call_ha_service("cover", "set_cover_position", entity, {"position": pos}); return f"{name} auf {pos}%" if ok else "Fehler"
                    elif domain == "climate":
                        if do == "state":
                            mode = "heat" if str(with_val).lower() == "on" else "off"
                            ok,_ = call_ha_service("climate", "set_hvac_mode", entity, {"hvac_mode": mode}); return f"{name} {with_val}" if ok else "Fehler"
                        elif do == "temp":
                            temp = float(with_val)
                            ok,_ = call_ha_service("climate", "set_temperature", entity, {"temperature": temp}); return f"{name} auf {temp} Grad" if ok else "Fehler"
                    elif domain == "fan":
                        if do == "state":
                            state = "turn_on" if str(with_val).lower() == "on" else "turn_off"
                            ok,_ = call_ha_service("fan", state, entity); return f"{name} {with_val}" if ok else "Fehler"
                        elif do == "speed":
                            speed = max(0, min(100, int(with_val)))
                            ok,_ = call_ha_service("fan", "set_percentage", entity, {"percentage": speed}); return f"{name} auf {speed}%" if ok else "Fehler"
                    elif domain == "media_player":
                        if do == "state":
                            w = str(with_val).lower()
                            service = "media_play" if w == "play" else "media_pause" if w == "pause" else "media_stop"
                            ok,_ = call_ha_service("media_player", service, entity); return f"{name} {w}" if ok else "Fehler"
                        elif do == "volume":
                            vol = max(0.0, min(1.0, float(with_val) / 100))
                            ok,_ = call_ha_service("media_player", "volume_set", entity, {"volume_level": vol}); return f"{name} Lautstärke {with_val}%" if ok else "Fehler"
                    return f"Befehl {do} wird für {name} nicht unterstützt."
                device_controller.__name__ = safe_name
                return device_controller

            ha_functions[safe_name] = make_controller(entity_id, domain, friendly_name)

            if domain == "light":
                desc = f"{friendly_name}. do: state[on/off] oder dim[1-100]"; params = {"type": "object", "properties": {"do": {"enum": ["state", "dim"]}, "with": {}}, "required": ["do", "with"]}
            elif domain == "switch":
                desc = f"{friendly_name}. do: state[on/off]"; params = {"type": "object", "properties": {"do": {"enum": ["state"]}, "with": {"enum": ["on", "off"]}}, "required": ["do", "with"]}
            elif domain == "cover":
                desc = f"{friendly_name} Rollo. do: state[open/close/stop] oder position[0-100]"; params = {"type": "object", "properties": {"do": {"enum": ["state", "position"]}, "with": {}}, "required": ["do", "with"]}
            elif domain == "climate":
                desc = f"{friendly_name} Heizung/Klima. do: state[on/off] oder temp"; params = {"type": "object", "properties": {"do": {"enum": ["state", "temp"]}, "with": {}}, "required": ["do", "with"]}
            elif domain == "fan":
                desc = f"{friendly_name} Lüfter. do: state[on/off] oder speed[0-100]"; params = {"type": "object", "properties": {"do": {"enum": ["state", "speed"]}, "with": {}}, "required": ["do", "with"]}
            elif domain == "media_player":
                desc = f"{friendly_name} Lautsprecher/TV. do: state[play/pause/stop] oder volume[0-100]"; params = {"type": "object", "properties": {"do": {"enum": ["state", "volume"]}, "with": {}}, "required": ["do", "with"]}
            else: continue
    
            new_tools.append({"type": "function", "function": {"name": safe_name, "description": desc, "parameters": params}})
    except Exception as e: print(f"[DEVICE ERROR] {e}")

    try:

        # Statische PC + MC Tools
        ha_functions.update({"set_volume": set_volume, "get_time": get_time, "minecraft_command": minecraft_command, "keep_listening": keep_listening})
        new_tools.extend(static_tools)
        new_tools.append({"type": "function", "function": {"name": "minecraft_command", "description": "Führt einen Befehl auf dem Minecraft Server aus. Nutze Minecraft Syntax ohne /", "parameters": {"type": "object", "properties": {"command": {"type": "string", "description": "Bsp: gamemode creative @p"}}, "required": ["command"]}}})

        with device_lock: tools = new_tools; globals().update(ha_functions)
        print(f"[UPDATE] {len(new_tools)} Tools aktiv")

    except Exception as e: print(f"[ERROR] {e}")

def device_updater():
    while True: generate_ha_tools(); time.sleep(600)
threading.Thread(target=device_updater, daemon=True).start()

# ========= 3. STATISCHE PC FUNKTIONEN =========
def set_volume(level: int):
    level = max(0, min(100, level))
    try:
        if "win" in os.sys.platform: subprocess.run(["nircmd.exe", "setsysvolume", str(int(level * 655.35))])
        else: subprocess.run(["amixer", "set", "Master", f"{level}%"])
        return f"Lautstärke {level}%"
    except: return "Fehler"

def get_time(): return time.strftime("Es ist %H:%M am %d.%m.%Y")

def switch_language(language: str):
    language = str(language).strip().lower()
    if language not in SUPPORTED_LANGUAGES:
        return f"Sprache nicht verfügbar: {language}. Verfügbar: {', '.join(SUPPORTED_LANGUAGES)}"
    global current_language
    try:
        ensure_vosk_model(language)
        voice_path = ensure_piper_voice(language)
        if voice_path:
            tts_voices[language] = load_piper_voice(language, voice_path)
    except Exception as error:
        return f"Could not load {LANGUAGE_NAMES[language]} speech models: {error}"
    current_language = language
    system_message = {"role": "system", "content": build_system_prompt(current_language)}
    if conversation_history:
        conversation_history[0] = system_message
    else:
        conversation_history.append(system_message)
    save_memory()
    return {
        "de": f"Sprache auf {LANGUAGE_NAMES[current_language]} gesetzt.",
        "en": f"Language switched to {LANGUAGE_NAMES[current_language]}.",
        "pl": f"Język zmieniono na {LANGUAGE_NAMES[current_language]}.",
        "ru": f"Язык переключён на {LANGUAGE_NAMES[current_language]}.",
        "it": f"Lingua cambiata in {LANGUAGE_NAMES[current_language]}.",
    }.get(current_language, f"Language switched to {LANGUAGE_NAMES[current_language]}.")


def set_auto_language_switch(enabled: bool):
    global auto_language_switch
    if isinstance(enabled, str):
        normalized = enabled.strip().lower()
        if normalized not in {"true", "false", "1", "0", "yes", "no", "on", "off"}:
            return "Ungültiger Wert. Verwende true oder false." if current_language == "de" else "Invalid value. Use true or false."
        enabled = normalized in {"true", "1", "yes", "on"}
    elif not isinstance(enabled, bool):
        return "Ungültiger Wert. Verwende true oder false." if current_language == "de" else "Invalid value. Use true or false."

    auto_language_switch = enabled
    save_memory()
    status_messages = {
        "de": ("Automatischer Sprachwechsel aktiviert.", "Automatischer Sprachwechsel deaktiviert."),
        "en": ("Automatic language switching enabled.", "Automatic language switching disabled."),
        "pl": ("Automatyczne przełączanie języka włączone.", "Automatyczne przełączanie języka wyłączone."),
        "ru": ("Автоматическое переключение языка включено.", "Автоматическое переключение языка выключено."),
        "it": ("Rilevamento automatico della lingua attivato.", "Rilevamento automatico della lingua disattivato."),
    }
    messages = status_messages.get(current_language, ("Automatic language switching enabled.", "Automatic language switching disabled."))
    return messages[0 if enabled else 1]


def set_activation_mode(mode: str):
    mode = str(mode).strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {"always": "always_listening", "continuous": "always_listening", "wake_word": "wakeword"}
    mode = aliases.get(mode, mode)
    if mode not in ACTIVATION_MODES:
        return f"Activation mode must be one of: {', '.join(sorted(ACTIVATION_MODES))}"

    if mode == "wakeword":
        try:
            ensure_wakeword_model()
        except Exception as error:
            return f"Could not start wakeword mode: {error}"

    global activation_mode
    activation_mode = mode
    save_memory()
    if mode == "wakeword":
        return "Wakeword mode enabled." if current_language != "de" else "Wakeword-Modus aktiviert."
    return "Always-listening mode enabled. Jarvis will respond to recognized speech." if current_language != "de" else "Dauerhören aktiviert. Jarvis reagiert auf erkannte Sprache."

static_tools = [
    {"type": "function", "function": {"name": "set_volume", "description": "PC Lautstärke", "parameters": {"type": "object", "properties": {"level": {"type": "integer"}}, "required": ["level"]}}},
    {"type": "function", "function": {"name": "get_time", "description": "Gibt die aktuelle lokale Uhrzeit und das Datum zurück. Verwende diese Funktion, wenn der Nutzer nach Uhrzeit oder Datum fragt.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "switch_language", "description": "Wechselt sofort Jarvis' Antwort- und Sprachausgabesprache. Verwende dieses Tool, wenn der Nutzer ausdrücklich die Sprache wechseln möchte. Die Auswahl wird gespeichert.", "parameters": {"type": "object", "properties": {"language": {"type": "string", "enum": list(SUPPORTED_LANGUAGES), "description": "Zielsprache"}}, "required": ["language"]}}},
    {"type": "function", "function": {"name": "set_auto_language_switch", "description": "Aktiviert oder deaktiviert die automatische Erkennung und Umschaltung der Sprache anhand der Nutzereingabe. Die Einstellung wird gespeichert.", "parameters": {"type": "object", "properties": {"enabled": {"type": "boolean", "description": "true zum Aktivieren, false zum Deaktivieren"}}, "required": ["enabled"]}}},
    {"type": "function", "function": {"name": "set_activation_mode", "description": "Wähle Jarvis-Aktivierung: wakeword wartet auf 'Hey Jarvis'; always_listening verarbeitet jede erkannte Sprache ohne Wakeword. Speichert die Einstellung.", "parameters": {"type": "object", "properties": {"mode": {"type": "string", "enum": ["wakeword", "always_listening"]}}, "required": ["mode"]}}}
]

# ========= 4. CORE KI LOGIK =========
TASK_KEYWORDS = {
    "Code": {
        "Code Generation": ("code", "programm", "implement", "schreib", "funktion", "python", "script"),
        "Debugging": ("debug", "fehler", "bug", "funktioniert nicht", "traceback", "exception"),
        "File I/O": ("datei", "file", "lesen", "schreiben", "speichern", "ordner"),
        "Shell Execution": ("terminal", "shell", "powershell", "befehl", "command", "ausführen"),
        "Code Review": ("code review", "prüfe den code", "review", "verbessere den code"),
        "Frontend & UI": ("frontend", "website", "webseite", "html", "css", "ui", "interface"),
        "Repo Scanning": ("repository", "repo", "codebase", "projekt durchsuchen"),
        "SQL & Database": ("sql", "datenbank", "database", "query", "tabelle"),
        "DevOps & Config": ("docker", "deploy", "devops", "config", "konfiguration", "ci/cd")
    },
    "Agent": {
        "Workflow Execution": ("workflow", "ablauf", "erledige", "automatisiere", "schritte"),
        "Multi-step Planning": ("plane", "plan", "mehrere schritte", "strategie"),
        "Web Research": ("recherchiere", "recherche", "websuche", "internet", "quellen"),
        "Tool Dispatch": ("schalte", "öffne", "starte", "steuere", "minecraft", "home assistant"),
        "Memory Extraction": ("merke dir", "erinnere dich", "speichere", "memory", "erinnerung")
    },
    "Data": {
        "Data Extraction": ("extrahiere", "extract", "daten aus", "parse", "strukturiere"),
        "Data Transformation": ("konvertiere", "transformiere", "csv", "json", "formatieren", "umwandeln")
    },
    "General": {
        "Classification": ("klassifiziere", "kategorisiere", "ordne zu", "label"),
        "Q&A & Knowledge": ("was ist", "wer ist", "erkläre", "warum", "wissen"),
        "Summarization": ("zusammenfassung", "zusammenfasse", "fasse zusammen", "kurz machen"),
        "Roleplay & Fiction": ("rollenspiel", "geschichte", "fiction", "fantasie", "charakter"),
        "Customer Support": ("kunden", "support", "beschwerde", "ticket"),
        "Conversation": ("unterhalte", "gespräch", "rede mit mir", "hallo"),
        "Context Writing": ("schreibe einen", "formuliere", "brief", "email", "text verfassen"),
        "Research & Reports": ("bericht", "analyse", "untersuche", "research"),
        "Math": ("rechne", "mathematik", "mathe", "gleichung", "prozent"),
        "Security Audit": ("sicherheit", "security", "vulnerability", "schwachstelle", "audit"),
        "Finance & Trading": ("finanzen", "aktie", "trading", "investment", "börse"),
        "Translation": ("übersetze", "übersetzung", "translate", "sprache"),
        "DevOps": ("server", "deployment", "monitoring", "logs")
    }
}

def select_models(text):
    """Use a free AI model to select the ranked models for the user's request."""
    normalized = text.casefold()
    scores = []
    for group, tasks in TASK_KEYWORDS.items():
        for task, keywords in tasks.items():
            score = sum(1 for keyword in keywords if keyword.casefold() in normalized)
            if score:
                scores.append((score, group, task))

    if not scores:
        group, task = "General", "Conversation"
    else:
        _, group, task = max(scores, key=lambda match: match[0])

    with MODEL_CATALOG_LOCK:
        configured_models = MODEL_BASED[group][task][:3]
    selected_models = order_models_by_latency(configured_models)
    if OFFLINE or not FAST_MODE:
        print(f"[ROUTER] {group} / {task}: {', '.join(selected_models)}")
        return selected_models

    with MODEL_CATALOG_LOCK:
        available_tasks = {
            group: list(tasks.keys()) for group, tasks in MODEL_BASED.items()
        }
        decision_candidates = list(dict.fromkeys(DECISION_MODELS + DECISION_MODELS_BACKUP))[:3]
    decision_prompt = (
        "Classify the user's request into exactly one group and task from this taxonomy. "
        "Return only a compact JSON object with exactly the keys group and task. "
        "Example: {\"group\":\"General\",\"task\":\"Math\"}. "
        "Do not explain or use markdown. Taxonomy: "
        f"{json.dumps(available_tasks, ensure_ascii=True)}. "
    )
    decision_errors = []
    if AI_PROVIDER == "openrouter":
        decision_candidates = [
            model for model in decision_candidates
            if model.endswith(":free") and model not in UNAVAILABLE_FREE_MODELS
        ]
    attempted_decision_models = set()
    while decision_candidates:
        decision_model = decision_candidates.pop(0)
        if decision_model in attempted_decision_models:
            continue
        attempted_decision_models.add(decision_model)
        try:
            response = create_chat_completion(
                model=decision_model,
                messages=[
                    {"role": "system", "content": decision_prompt},
                    {"role": "user", "content": text}
                ],
                max_tokens=100,
                temperature=0,
                response_format={"type": "json_object"}
            )
            decision_message = response.choices[0].message
            decision_text = decision_message.content or getattr(decision_message, "reasoning", "") or ""
            decision = parse_model_decision(decision_text, available_tasks)
            group = decision["group"]
            task = decision["task"]
            with MODEL_CATALOG_LOCK:
                configured_models = MODEL_BASED.get(group, {}).get(task, [])
            if configured_models:
                selected_models = order_models_by_latency(configured_models[:3])
                print(f"[DECISION] {group} / {task}: {', '.join(selected_models)}")
                return selected_models
        except Exception as error:
            decision_errors.append(f"{decision_model}: {error}")
            if is_free_model_unavailable_error(error):
                evict_unavailable_free_model(decision_model)
                with MODEL_CATALOG_LOCK:
                    decision_candidates.extend(
                        candidate for candidate in DECISION_MODELS + DECISION_MODELS_BACKUP
                        if candidate not in attempted_decision_models
                        and candidate not in UNAVAILABLE_FREE_MODELS
                    )

    if decision_errors:
        print(f"[DECISION] AI classification unavailable; using backup router ({'; '.join(decision_errors)})")
    print(f"[ROUTER] {group} / {task}: {', '.join(selected_models)}")
    return selected_models

def parse_model_decision(decision_text, available_tasks):
    """Normalize common decision-model schemas into a validated group/task pair."""
    decision_text = decision_text.strip()
    if not decision_text:
        raise ValueError("Decision model returned empty content")

    try:
        decision = json.loads(decision_text)
    except json.JSONDecodeError:
        json_match = re.search(r"\{[^{}]*\}", decision_text, re.DOTALL)
        if json_match:
            decision = json.loads(json_match.group(0))
        else:
            group_match = re.search(
                r"(?:group|gruppe|macro[_ ]category|category)\s*[:=]\s*[`\"']?([^`\"'\n,]+)",
                decision_text,
                re.IGNORECASE
            )
            task_match = re.search(
                r"(?:task|aufgabe|display[_ ]name|task[_ ]name)\s*[:=]\s*[`\"']?([^`\"'\n]+)",
                decision_text,
                re.IGNORECASE
            )
            if not group_match or not task_match:
                raise ValueError(f"Decision model returned no usable group/task: {decision_text[:160]!r}")
            decision = {"group": group_match.group(1).strip(), "task": task_match.group(1).strip()}

    if not isinstance(decision, dict):
        raise ValueError("Decision must be a JSON object")

    def normalize(value):
        return re.sub(r"[^a-z0-9]+", "", str(value).casefold())

    group_value = next(
        (decision[key] for key in ("group", "macro_category", "macroCategory", "category") if key in decision),
        ""
    )
    task_value = next(
        (decision[key] for key in ("task", "task_name", "taskName", "display_name", "displayName", "classification") if key in decision),
        ""
    )
    group_normalized = normalize(group_value)
    task_normalized = normalize(task_value)
    normalized_groups = {normalize(group): group for group in available_tasks}
    group = normalized_groups.get(group_normalized)

    task_matches = [
        (candidate_group, candidate_task)
        for candidate_group, candidate_tasks in available_tasks.items()
        for candidate_task in candidate_tasks
        if normalize(candidate_task) == task_normalized
    ]
    if not task_matches and task_normalized:
        task_matches = [
            (candidate_group, candidate_task)
            for candidate_group, candidate_tasks in available_tasks.items()
            for candidate_task in candidate_tasks
            if normalize(candidate_task) in task_normalized or task_normalized in normalize(candidate_task)
        ]

    if group and task_matches:
        matching_task = next((match for match in task_matches if match[0] == group), None)
        if matching_task:
            return {"group": matching_task[0], "task": matching_task[1]}
    elif not group and len(task_matches) == 1:
        return {"group": task_matches[0][0], "task": task_matches[0][1]}

    raise ValueError(f"Invalid decision fields: group={group_value!r}, task={task_value!r}")

def chat_with_fallback(messages, model_list=None):
    with device_lock: current_tools = tools.copy()
    candidates = list(model_list or [])
    candidates.extend(model for model in MODELS if model not in candidates)
    last_error = None
    attempted_models = set()
    while True:
        candidates = [
            model for model in candidates
            if (AI_PROVIDER == "ollama" or (
                model.endswith(":free") and model not in UNAVAILABLE_FREE_MODELS
            )) and model not in attempted_models
        ]
        if not candidates:
            break
        model = order_models_by_latency(candidates)[0]
        attempted_models.add(model)
        started = time.perf_counter()
        try:
            res = create_chat_completion(model=model, messages=messages, tools=current_tools, tool_choice="auto", max_tokens=500)
            choices = getattr(res, "choices", None)
            if not choices or getattr(choices[0], "message", None) is None:
                raise ValueError(f"Model {model} returned no completion choices")
            message = choices[0].message
            if not message.content and not message.tool_calls:
                finish_reason = getattr(choices[0], "finish_reason", None)
                raise ValueError(f"Model {model} returned empty content (finish_reason={finish_reason})")
            record_model_latency(model, time.perf_counter() - started)
            return res, model
        except Exception as error:
            last_error = error
            if is_free_model_unavailable_error(error):
                evict_unavailable_free_model(model)
                candidates.extend(candidate for candidate in MODELS if candidate not in candidates)
            continue
    raise Exception(f"Kein Modell verfügbar: {last_error}")

def summarize_conversation(history, language):
    messages = build_summary_messages(history, summary, language)
    if not messages:
        return ""
    res, _ = chat_with_fallback(messages)
    return clean_summary(res.choices[0].message.content)

def execute_tool_call(tool_name, raw_arguments=None):
    tool_function = globals().get(tool_name)
    if tool_function is None:
        return f"Unbekanntes Tool: {tool_name}"
    raw_arguments = raw_arguments or "{}"
    try:
        arguments = json.loads(raw_arguments)
        if not isinstance(arguments, dict):
            raise ValueError("Tool-Argumente müssen ein JSON-Objekt sein.")
        return tool_function(**arguments)
    except (json.JSONDecodeError, TypeError, ValueError) as error:
        return f"Ungültige Argumente für {tool_name}: {error}"


def detect_and_execute_plaintext_tool(response_text):
    if not response_text or not isinstance(response_text, str):
        return None
    text = response_text.strip()
    if not text:
        return None

    no_arg_tools = {"keep_listening": keep_listening, "get_time": get_time}
    argument_tools = {
        "terminal_command": terminal_command,
        "web_search": web_search,
        "minecraft_command": minecraft_command,
        "set_volume": set_volume,
        "switch_language": switch_language,
        "set_auto_language_switch": set_auto_language_switch,
        "set_activation_mode": set_activation_mode,
    }

    lowered = text.casefold()
    for tool_name, tool_function in no_arg_tools.items():
        if lowered == tool_name.casefold() or re.fullmatch(rf"\s*{re.escape(tool_name)}\s*\(\s*\)\s*", text, re.IGNORECASE):
            return tool_function()

    for tool_name, tool_function in argument_tools.items():
        pattern = rf"{re.escape(tool_name)}\s*\((.*)\)"
        match = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
        if match:
            return execute_tool_call(tool_name, match.group(1))

    for tool_name, tool_function in argument_tools.items():
        if re.search(rf"\b{re.escape(tool_name)}\b", text, re.IGNORECASE):
            return None

    return None


def ask_ai(text):
    global conversation_history, summary, current_language
    if not conversation_history:
        conversation_history = DEFAULT_HISTORY.copy()
    conversation_history[0] = {"role": "system", "content": build_system_prompt(current_language)}
    model_list = select_models(text)
    conversation_history.append({"role": "user", "content": text})
    if len(conversation_history) > 16 and time.time() - (getattr(ask_ai, "last_summary_ts", 0)) > 45:
        try:
            new_summary = summarize_conversation(conversation_history[1:-8], current_language)
            if new_summary:
                summary = new_summary
                conversation_history = [conversation_history[0]] + conversation_history[-8:]
                save_memory()
            else:
                print("[MEMORY] Summarization returned no useful summary; keeping the full conversation history.")
        except Exception as error:
            print(f"[MEMORY] Could not summarize conversation; keeping the full conversation history: {error}")
        finally:
            ask_ai.last_summary_ts = time.time()

    response, _ = chat_with_fallback(history_with_summary(conversation_history, summary), model_list)
    tool_rounds = 0
    while True:
        msg = response.choices[0].message
        if not msg.tool_calls:
            ai_message = msg.content or ""
            auto_tool_result = detect_and_execute_plaintext_tool(ai_message)
            if auto_tool_result is not None:
                ai_message = str(auto_tool_result)
            break
        if tool_rounds >= 5:
            ai_message = "Ich konnte die angeforderte Aktion nicht abschließen."
            break

        conversation_history.append(msg.model_dump(exclude_none=True))
        for tc in msg.tool_calls:
            tool_name = getattr(tc.function, "name", None)
            result = execute_tool_call(tool_name, getattr(tc.function, "arguments", None))
            conversation_history.append({"role": "tool", "tool_call_id": tc.id, "content": result})
        tool_rounds += 1
        response, _ = chat_with_fallback(history_with_summary(conversation_history, summary), model_list)
    conversation_history.append({"role": "assistant", "content": ai_message}); save_memory(); return ai_message

# ========= 5. SPEECH LOOP =========
r = sr.Recognizer()
vosk_models = {}

def recognize_offline(audio, language):
    model_path = resolve_vosk_model_path(language)
    if not os.path.isdir(model_path):
        raise FileNotFoundError(f"Vosk {LANGUAGE_NAMES[language]} model directory not found: {model_path}")
    if language not in vosk_models:
        from vosk import Model
        vosk_models[language] = Model(model_path)
    from vosk import KaldiRecognizer
    recognizer = KaldiRecognizer(vosk_models[language], 16000)
    recognizer.AcceptWaveform(audio.get_raw_data(convert_rate=16000, convert_width=2))
    result = json.loads(recognizer.FinalResult())
    words = result.get("result", [])
    confidence = sum(word.get("conf", 0) for word in words) / len(words) if words else 0
    return result.get("text", ""), confidence

def listen(timeout=60):
    global current_language
    try:
        with sr.Microphone(**MIC_ARGS) as source:
            if not getattr(r, "_jarvis_adjusted", False):
                r.adjust_for_ambient_noise(source, duration=0.05)
                r._jarvis_adjusted = True
            if activation_mode == "wakeword":
                print("...höre zu")

            r.pause_threshold = 0.8
            r.phrase_threshold = 0.35
            r.non_speaking_duration = 0.7

            audio = r.listen(
                source,
                timeout=min(timeout, LISTEN_TIMEOUT),
                phrase_time_limit=min(20, LISTEN_PHRASE_LIMIT)
            )

        candidates = []
        preferred_languages = [current_language]
        if auto_language_switch:
            preferred_languages += [
                language for language in SUPPORTED_LANGUAGES
                if language != current_language
                and os.path.isfile(os.path.join(resolve_vosk_model_path(language), "am", "final.mdl"))
            ]
        for language in preferred_languages:
            try:
                if OFFLINE:
                    transcript, confidence = recognize_offline(audio, language)
                else:
                    transcript = r.recognize_google(audio, language=LANGUAGE_LOCALES[language])
                    confidence = 0
                if transcript:
                    candidates.append((language, transcript, confidence))
            except sr.UnknownValueError:
                continue
            except FileNotFoundError as error:
                print(f"[ASR] {error}")

        text, transcript_language = choose_transcript(candidates, current_language)
        if not text and activation_mode == "wakeword":
            print("Nichts verstanden")
            return None
        if auto_language_switch:
            current_language = transcript_language
        print(f"Du ({LANGUAGE_NAMES[current_language]}): {text}")
        return text

    except sr.WaitTimeoutError:
        print("Keine Sprache erkannt")
        return None

    except sr.UnknownValueError:
        print("Nichts verstanden")
        return None

    except sr.RequestError as e:
        print(f"Spracherkennung nicht erreichbar: {e}")
        return None

    except Exception as e:
        print(f"[MIC ERROR] {e}")
        return None

def ensure_wakeword_model():
    global wakeword_model
    if wakeword_model is None:
        import openwakeword
        if not OFFLINE:
            openwakeword.utils.download_models()
        wakeword_model = openwakeword.Model(
            wakeword_models=[WAKEWORD_MODEL],
            inference_framework="onnx"
        )
        time.sleep(5)
    return wakeword_model


def wait_for_activation():
    global wakeword_model
    if keep_listening_event.is_set():
        keep_listening_event.clear()
        print(">>> Folgefrage ohne Wakeword. <<<")
        return

    if activation_mode == "always_listening":
        tts_finished_event.wait()
        return

    model = ensure_wakeword_model()
    import numpy as np
    with sr.Microphone(**MIC_ARGS) as source:
        while True:
            audio_bytes = source.stream.read(MIC_ARGS["chunk_size"])
            audio_data = np.frombuffer(audio_bytes, dtype=np.int16)
            if len(audio_data) != MIC_ARGS["chunk_size"]:
                continue

            prediction = model.predict(audio_data)
            if prediction.get(WAKEWORD_MODEL, 0) > 0.5:
                print(">>> Wakeword erkannt! <<<")
                model.reset()
                return


if __name__ == "__main__":
    wakeword_model = None
    if activation_mode == "wakeword":
        print(">>> Lade Wakeword...")
        ensure_wakeword_model()
        print(">>> Sag 'Hey Jarvis' <<<")
    else:
        print(">>> Dauerhören aktiv. Sprich, wenn du Jarvis etwas sagen möchtest. <<<")

    while True:
        try:
            wait_for_activation()
            user_text = listen()
            if user_text:
                answer = ask_ai(user_text)
                print(f"Jarvis: {answer}")
                speak(answer, current_language)
            if wakeword_model is not None:
                wakeword_model.reset()

        except KeyboardInterrupt:
            save_memory()
            break

        except Exception as e:
            print(f"[ERROR] {e}")
            time.sleep(1)
