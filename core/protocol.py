PROTOCOL_VERSION = 1

REGISTER = "station.register"
HEARTBEAT = "station.heartbeat"
WAKEWORD = "station.wakeword"
SESSION_STARTED = "station.session.started"
SESSION_ENDED = "station.session.ended"
AUDIO_START = "station.audio.start"
AUDIO_CHUNK = "station.audio.chunk"
AUDIO_STOP = "station.audio.stop"
TRANSCRIPT = "station.transcript"
SPEECH_START = "server.speech.start"
SPEECH_CHUNK = "server.speech.chunk"
SPEECH_STOP = "server.speech.stop"
INTERRUPT = "server.interrupt"
STATUS = "station.status"

CONTROL_EVENTS = {
    REGISTER, HEARTBEAT, WAKEWORD, SESSION_STARTED, SESSION_ENDED,
    TRANSCRIPT, INTERRUPT, STATUS,
}
AUDIO_EVENTS = {AUDIO_START, AUDIO_CHUNK, AUDIO_STOP, SPEECH_START, SPEECH_CHUNK, SPEECH_STOP}
