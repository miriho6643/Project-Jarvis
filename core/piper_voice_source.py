from pathlib import PurePosixPath
from typing import NamedTuple
from urllib.parse import urlsplit, urlunsplit


class PiperVoiceSource(NamedTuple):
    model_url: str
    config_url: str
    filename: str


def resolve_piper_voice_link(link, config_url=None):
    link = str(link or "").strip()
    parsed = urlsplit(link)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Piper voice link must be an http(s) URL")

    path = parsed.path.rstrip("/")
    path_parts = [part for part in path.split("/") if part]
    if parsed.netloc.lower() in {"huggingface.co", "www.huggingface.co"} and len(path_parts) == 2:
        repository = "/".join(path_parts)
        base_url = f"https://huggingface.co/{repository}/resolve/main"
        return PiperVoiceSource(
            f"{base_url}/model.onnx",
            config_url or f"{base_url}/config.json",
            f"{path_parts[-1]}.onnx",
        )

    if path.lower().endswith(".onnx"):
        if parsed.netloc.lower() in {"huggingface.co", "www.huggingface.co"}:
            path = path.replace("/blob/", "/resolve/")
            model_url = urlunsplit((parsed.scheme, parsed.netloc, path, parsed.query, ""))
        else:
            model_url = link
        filename = PurePosixPath(path).name
        model_parts = urlsplit(model_url)
        inferred_config_url = urlunsplit((
            model_parts.scheme,
            model_parts.netloc,
            model_parts.path + ".json",
            model_parts.query,
            "",
        ))
        return PiperVoiceSource(model_url, config_url or inferred_config_url, filename)

    raise ValueError(
        "Use a Hugging Face model page with model.onnx/config.json, "
        "or a direct .onnx file link"
    )


def piper_voice_source(language, details, environ):
    suffix = language.upper()
    custom_link = environ.get(f"PIPER_VOICE_URL_{suffix}", "").strip()
    custom_config_url = environ.get(f"PIPER_VOICE_CONFIG_URL_{suffix}", "").strip() or None
    if custom_link:
        return resolve_piper_voice_link(custom_link, custom_config_url)

    primary = details.get("piper_primary")
    if primary:
        return PiperVoiceSource(
            primary["model_url"],
            primary["config_url"],
            primary["filename"],
        )

    filename = details["piper_path"].rsplit("/", 1)[-1]
    model_url = (
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
        + details["piper_path"]
    )
    return PiperVoiceSource(model_url, model_url + ".json", filename)
