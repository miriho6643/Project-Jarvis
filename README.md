# Jarvis Voice Assistant

A personal, voice-controlled assistant for Windows. Jarvis connects to a local Ollama model or OpenRouter, supports offline speech recognition and speech output, and can call configured Home Assistant, Minecraft RCON, web search, and terminal tools.

## Features

- Local Ollama or OpenRouter chat completions
- Wake-word and microphone input
- Switchable `wakeword` and `always_listening` activation modes
- Vosk offline speech recognition and Piper text-to-speech
- Language switching and automatic input-language detection
- Home Assistant device controls and Minecraft RCON commands
- Optional web search and local terminal commands
- Persistent conversation and language preference in `memory.json`

The language catalog includes 24 language codes with Vosk and Piper assets currently mapped in `language_catalog.py`. Actual language detection requires the relevant Vosk model to be installed; generated audio requires the corresponding Piper voice.

## Requirements

- Python 3.10 or newer
- Windows (the microphone/device setup and application launching are currently Windows-oriented)
- Ollama installed locally, or an OpenRouter API key
- A working microphone and audio output device
- Optional: Home Assistant and/or a Minecraft server with RCON enabled

## Setup

Open PowerShell in the project directory and run:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Edit `.env` before starting Jarvis. It is the server/main assistant configuration file; `main.py` and `server.py` both read it from the project directory. The setup command above preserves an existing `.env`. Never commit it or put API keys, Home Assistant tokens, RCON passwords, or personal conversation data in Git.

The station client has its own file, `.env.client`, and does not read settings from `.env`. On the computer or Raspberry Pi that runs `station_client.py`, create it from the template if it does not already exist:

```powershell
if (!(Test-Path .env.client)) { Copy-Item .env.client.example .env.client }
```

On Linux, use `cp .env.client.example .env.client` only when `.env.client` does not already exist. Set `JARVIS_CLIENT_SERVER_URL`, station ID, and the matching station token there. Configure the accepted station ID/token pair on the server in `STATION_TOKENS` in `.env`.

If you previously kept station-client settings in `.env`, leave that file intact and copy the values you need into `.env.client` using the `JARVIS_CLIENT_*` names below. The client no longer reads the old shared names; keep the server's `STATION_TOKENS` mapping in `.env` so the station can authenticate.

For Ollama, install/start Ollama and pull the model named by `OLLAMA_MODEL`, for example:

```powershell
ollama pull gemma4:26b
```

Set `AI_PROVIDER=ollama` for local inference. To use OpenRouter instead, set `AI_PROVIDER=openrouter` and replace `AI_API_KEY` with your own key.

## Speech assets

Jarvis automatically checks/downloads assets for the active language. For German speech synthesis, it prefers the high-quality [Jarvis voice model](https://huggingface.co/ufozone/piper-de_DE-jarvis-high) and downloads it with its config on first use. If it cannot download or load that voice, Jarvis falls back to the Piper Thorsten medium voice. Switching to another language downloads that language's Vosk model and Piper voice on demand. Automatic language detection checks other Vosk models that are already installed locally.

The Jarvis German voice is licensed **CC BY-NC-SA 4.0**: it is for non-commercial use only, and redistribution must include its license. Review the [model card](https://huggingface.co/ufozone/piper-de_DE-jarvis-high) before use or redistribution. Downloaded model files stay in the ignored `voices/` directory and are not included in this repository.

To compare German voices, listen to the [Piper samples](https://rhasspy.github.io/piper-samples/). Other options in the official catalog include [Thorsten High](https://huggingface.co/rhasspy/piper-voices/tree/main/de/de_DE/thorsten/high), [Thorsten Emotional Medium](https://huggingface.co/rhasspy/piper-voices/tree/main/de/de_DE/thorsten_emotional/medium), and [Kerstin Medium](https://huggingface.co/rhasspy/piper-voices/tree/main/de/de_DE/kerstin/medium). Quality and voice style are subjective; check each voice's model card and license before choosing.

### Add or change a voice with a link

Set `PIPER_VOICE_URL_<LANGUAGE>` in `.env`, then restart Jarvis. For example, to keep using the built-in German Jarvis voice:

```dotenv
PIPER_VOICE_URL_DE=https://huggingface.co/ufozone/piper-de_DE-jarvis-high
```

A Hugging Face model-page link is expected to contain `model.onnx` and `config.json`. Alternatively, use a direct `.onnx` download link; Jarvis derives the usual `.onnx.json` config URL. Set `PIPER_VOICE_CONFIG_URL_DE` too if the config has a different URL or filename. Voice assets download automatically to the ignored `voices/` folder. `PIPER_MODEL_PATH_<LANGUAGE>` still overrides the local model file location. Existing voice fallback settings remain in effect when a preferred voice fails.

To preload all catalog assets, run:

```powershell
python install_assets.py
```

This downloads models and voices for all 24 catalog languages and can use several gigabytes of bandwidth and disk space. You can instead select a smaller set, such as `LANGUAGES=de,en,pl`, in the server/main `.env`; `DEFAULT_LANGUAGE` must be included in that set.

Model files are intentionally excluded from GitHub by `.gitignore`. They are downloaded from the Vosk and Piper repositories at runtime or by the installer. Review the upstream licenses and terms for model assets before redistributing them.

## Configuration

There are two configuration files, used by different processes:

- **Server and assistant:** `.env`, loaded by `main.py` and `server.py`. Start from `.env.example`.
- **Station microphone client:** `.env.client`, loaded only by `station_client.py`. Start from `.env.client.example`.

The files are intentionally separate. The station client uses `JARVIS_CLIENT_*` names, so microphone, room, and station settings do not accidentally become the assistant's settings. A shell environment variable with the same name takes precedence over the value in the relevant file. Command-line options such as `--server` override client file values.

### Server/main `.env`

| Variable | Meaning |
| --- | --- |
| `AI_PROVIDER` | AI backend: `ollama` for local Ollama or `openrouter` for the cloud API. |
| `OLLAMA_MODEL` | Model name already available from Ollama. |
| `OLLAMA_BASE_URL` | Ollama OpenAI-compatible API URL. |
| `OLLAMA_API_KEY` | Ollama API key; commonly the literal `ollama` for local service. |
| `AI_BASE_URL` | OpenRouter API URL. |
| `AI_API_KEY` | Private OpenRouter API key; only needed with `AI_PROVIDER=openrouter`. |
| `OFFLINE_MODE` | Legacy compatibility flag; prefer `AI_PROVIDER` to select the provider. |
| `LANGUAGES` | Speech language codes, comma-separated, or `all`. |
| `DEFAULT_LANGUAGE` | Assistant's initial language; must be enabled in `LANGUAGES`. |
| `AUTO_LANGUAGE_SWITCH` | Whether Jarvis may identify and switch to the speaker's language. |
| `AUTO_INSTALL_ASSETS` | Download missing Vosk/Piper assets automatically. |
| `FAST_MODE` | Enable the assistant's faster-response options where supported. |
| `LISTEN_TIMEOUT`, `LISTEN_PHRASE_LIMIT` | Speech-recognition timeout and maximum phrase duration, in seconds. |
| `ACTIVATION_MODE` | Assistant microphone default: `wakeword` or `always_listening`. Saved preference in `memory.json` can take precedence. |
| `VOSK_MODEL_PATH`, `VOSK_MODEL_PATH_<LANG>` | Optional Vosk model directory overrides. |
| `PIPER_MODEL_PATH_<LANG>` | Optional Piper voice file override for a language. |
| `PIPER_VOICE_URL_<LANG>` | Optional Hugging Face model-page or direct ONNX link for that language's preferred Piper voice. |
| `PIPER_VOICE_CONFIG_URL_<LANG>` | Optional config link when it is not at the model page's `config.json` or beside the ONNX file. |
| `HA_URL`, `BEARER_TOKEN` | Optional Home Assistant API URL and private access token. Leave the token blank if unused. |
| `MC_RCON_HOST`, `MC_RCON_PORT`, `MC_RCON_PASSWORD` | Optional Minecraft RCON connection settings. Keep the password private. |
| `JARVIS_SERVER_HOST` | Address to bind the central server. `127.0.0.1` is local-only; `0.0.0.0` accepts network connections and should only be used on a trusted/protected network. |
| `JARVIS_SERVER_PORT` | TCP port for the central HTTP/WebSocket server. |
| `JARVIS_MEMORY_DB` | SQLite database path; relative paths are based on the project directory. |
| `JARVIS_DASHBOARD_TOKEN` | Secret required for protected dashboard API requests. Use a long random value. |
| `STATION_HEARTBEAT_TIMEOUT` | Seconds without a heartbeat before a station is shown offline. |
| `STATION_TOKENS` | JSON object mapping allowed station IDs to their tokens. Keep these secrets on the server; each client's token must match its ID here. |

### Station client `.env.client`

| Variable | Meaning |
| --- | --- |
| `JARVIS_CLIENT_SERVER_URL` | Central server address reachable from the station, for example `http://192.168.1.20:8000`. |
| `JARVIS_CLIENT_STATION_ID` | Station identifier; must be a key in the server's `STATION_TOKENS`. |
| `JARVIS_CLIENT_STATION_TOKEN` | Token paired with that station ID in the server's `STATION_TOKENS`. Keep it private. |
| `JARVIS_CLIENT_ROOM` | Human-readable station room name shown in the dashboard. |
| `JARVIS_CLIENT_MODE` | Station capture mode: `wakeword` or `always_listening`. Independent of assistant `ACTIVATION_MODE`. |
| `JARVIS_CLIENT_MIC_DEVICE` | Optional audio-device index or name; blank uses the system default. |
| `JARVIS_CLIENT_LANGUAGE` | Language code reported when a wakeword starts a session. |
| `JARVIS_CLIENT_HEARTBEAT_INTERVAL` | Seconds between presence updates; keep it shorter than server `STATION_HEARTBEAT_TIMEOUT` (default 10s vs 30s). |

The assistant also stores active language and conversation history in `memory.json`, which is local and ignored by Git.

## Run

```powershell
python main.py
```

## Central server

Start the authenticated central gateway:

```powershell
python server.py
```

Set `JARVIS_DASHBOARD_TOKEN` and station credentials in `.env` before exposing the server on a network. The dashboard is available at `http://SERVER:PORT/`; protected API data requires the dashboard token.

## Raspberry Pi station

On a Raspberry Pi 4, install the requirements, create `.env.client` from `.env.client.example`, and set the central server URL plus matching station ID/token. Then run:

```bash
python station_client.py
```

The station performs local wakeword detection, sends audio to the server, plays centralized TTS audio, and reconnects automatically. The CLI options `--server`, `--station-id`, `--room`, `--token`, `--mode`, and `--device` override their `.env.client` settings.

In `wakeword` mode, say “Hey Jarvis” before speaking. In `always_listening` mode, the station continuously listens and sends speech without a wake word; it waits until Jarvis's speech finishes before listening again. Set the station's capture mode with `JARVIS_CLIENT_MODE` in `.env.client`; set the assistant microphone default separately with `ACTIVATION_MODE` in `.env`. Always-listening can react to nearby conversation or media, so use it in a suitable private environment. Configure the station microphone with `JARVIS_CLIENT_MIC_DEVICE` or `--device`.

## Security notes

The `terminal_command` tool executes local shell commands. Use this assistant only with models and people you trust, and review commands before allowing them to run. Keep `.env`, `.env.client`, and `memory.json` private. If a secret was ever committed, rotate it; adding it to `.gitignore` does not remove it from Git history.

## GitHub upload

Install Git, then from the project directory:

```powershell
git init
git add .
git status
git commit -m "Prepare Jarvis project for GitHub"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/YOUR-REPOSITORY.git
git push -u origin main
```

Before committing, inspect `git status` and confirm `.env`, `.env.client`, `memory.json`, `models/`, and `voices/` are not staged. Choose and add a `LICENSE` file if you want to grant others permission to reuse or modify the source; no license is included by default.
