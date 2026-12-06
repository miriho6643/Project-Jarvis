import threading


class JarvisAgentAdapter:
    def __init__(self):
        self._lock = threading.RLock()
        self._jarvis = None

    def _load(self):
        with self._lock:
            if self._jarvis is None:
                import main as jarvis
                self._jarvis = jarvis
        return self._jarvis

    def ask(self, text):
        jarvis = self._load()
        return jarvis.ask_ai(text)

    def language(self):
        return self._load().current_language

    def transcribe(self, pcm_bytes, language=None):
        jarvis = self._load()
        import speech_recognition as sr
        language = language or jarvis.current_language
        audio = sr.AudioData(pcm_bytes, 16000, 2)
        try:
            text, confidence = jarvis.recognize_offline(audio, language)
            return text.strip(), float(confidence)
        except Exception:
            return "", 0.0

    def synthesize(self, text, language=None):
        jarvis = self._load()
        language = language or jarvis.current_language
        voice = jarvis.tts_voices.get(language)
        if voice is None:
            return []
        chunks = []
        try:
            for chunk in voice.synthesize(text):
                chunks.append({
                    "sample_rate": chunk.sample_rate,
                    "channels": 1,
                    "dtype": "int16",
                    "audio": chunk.audio_int16_bytes,
                })
        except Exception:
            return []
        return chunks
