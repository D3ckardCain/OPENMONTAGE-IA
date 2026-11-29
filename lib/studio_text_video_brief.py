"""Project-scoped, non-generative brief persistence for local Wan T2V."""
from __future__ import annotations
import math
from pathlib import Path
from lib import production_studio as studio, studio_editor as editor

MAX_REQUEST_CHARS = 12000
MAX_REQUIREMENT_CHARS = 2000
MAX_DURATION_SECONDS = 3600
MAX_CLIP_SECONDS = 81 / 16
REQUIREMENTS = ("protagonist", "action", "place", "moment", "appearance", "secondary_characters", "sound")
ACKNOWLEDGEMENTS = ("allow_single_short_clip", "accept_silent_output")

def _paths(pid: str) -> tuple[Path, Path]:
    project = studio.project_path(pid)
    editor.state(pid)
    folder = project / "artifacts" / "text_to_video"
    folder.resolve().relative_to(project.resolve())
    record = folder / "brief.json"
    if folder.is_symlink() or record.is_symlink():
        raise ValueError("No se permiten rutas enlazadas para el encargo de vídeo")
    return project, record

def _default() -> dict:
    return {
        "version": "1.0", "original_request": "", "requested_duration_seconds": None,
        "duration_origin": "not_specified",
        "requirements": {key: "" for key in REQUIREMENTS},
        "acknowledgements": {key: False for key in ACKNOWLEDGEMENTS},
        "technical_plan": {"status": "duration_not_specified", "maximum_clip_seconds": MAX_CLIP_SECONDS,
                           "segments": [], "scene_generation_available": False, "assembly_available": False},
        "workflow_constraints_readable": True, "comfyui_preflight_performed": False,
        "required_models_checked": False,
    }

def _text(value: object, name: str, maximum: int) -> str:
    if not isinstance(value, str) or len(value) > maximum or "\x00" in value:
        raise ValueError(f"Campo inválido: {name}")
    return value

def _duration(value: object) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("La duración debe ser numérica")
    if not math.isfinite(value) or not 0.1 <= value <= MAX_DURATION_SECONDS:
        raise ValueError(f"La duración debe estar entre 0.1 y {MAX_DURATION_SECONDS} segundos")
    return float(value)

def _segments(duration: float | None) -> list[dict]:
    if duration is None:
        return []
    count = math.ceil(duration / MAX_CLIP_SECONDS)
    if count > 720:
        raise ValueError("La duración produciría demasiados tramos técnicos")
    result = []
    for index in range(count):
        start = index * MAX_CLIP_SECONDS
        length = min(MAX_CLIP_SECONDS, duration - start)
        result.append({"index": index + 1, "start_seconds": round(start, 6),
                       "end_seconds": round(start + length, 6), "duration_seconds": round(length, 6),
                       "description": None, "status": "requires_scene_authoring"})
    return result

def get_brief(pid: str) -> dict:
    _, record = _paths(pid)
    with studio.LOCK:
        if not record.is_file():
            return _default()
        value = studio.read_json(record)
        if not isinstance(value, dict) or value.get("version") != "1.0":
            raise ValueError("El encargo guardado no tiene un formato compatible")
        return value

def save_brief(pid: str, data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Se requiere un objeto JSON")
    allowed = {"original_request", "requested_duration_seconds", "requirements", "acknowledgements"}
    if set(data) - allowed:
        raise ValueError("El encargo contiene campos desconocidos")
    original = _text(data.get("original_request", ""), "original_request", MAX_REQUEST_CHARS)
    raw_requirements = data.get("requirements", {})
    raw_ack = data.get("acknowledgements", {})
    if not isinstance(raw_requirements, dict) or set(raw_requirements) - set(REQUIREMENTS):
        raise ValueError("Requisitos inválidos")
    if not isinstance(raw_ack, dict) or set(raw_ack) - set(ACKNOWLEDGEMENTS):
        raise ValueError("Confirmaciones inválidas")
    requirements = {key: _text(raw_requirements.get(key, ""), key, MAX_REQUIREMENT_CHARS) for key in REQUIREMENTS}
    acknowledgements = {}
    for key in ACKNOWLEDGEMENTS:
        value = raw_ack.get(key, False)
        if type(value) is not bool:
            raise ValueError(f"Confirmación inválida: {key}")
        acknowledgements[key] = value
    duration = _duration(data.get("requested_duration_seconds"))
    if not original.strip() and not any(value.strip() for value in requirements.values()):
        raise ValueError("Describe el vídeo antes de guardar el encargo")
    segments = _segments(duration)
    brief = {
        "version": "1.0", "original_request": original,
        "requested_duration_seconds": duration,
        "duration_origin": "user_field" if duration is not None else "not_specified",
        "requirements": requirements, "acknowledgements": acknowledgements,
        "technical_plan": {"status": "requires_scene_authoring" if segments else "duration_not_specified",
                           "maximum_clip_seconds": MAX_CLIP_SECONDS, "segments": segments,
                           "scene_generation_available": False, "assembly_available": False},
        "workflow_constraints_readable": True, "comfyui_preflight_performed": False,
        "required_models_checked": False,
    }
    project, record = _paths(pid)
    with studio.LOCK:
        record.parent.mkdir(parents=True, exist_ok=True)
        if record.parent.is_symlink() or record.is_symlink():
            raise ValueError("No se permiten rutas enlazadas para el encargo de vídeo")
        record.resolve().relative_to(project.resolve())
        studio.save_json(record, brief)
    return brief

def validate_generation(pid: str, data: dict) -> None:
    """Keep clip-length and silent-output acknowledgements independent."""
    if type(data.get("allow_single_short_clip", False)) is not bool:
        raise ValueError("La confirmación de clip corto debe ser booleana")
    if type(data.get("accept_silent_output", False)) is not bool:
        raise ValueError("La confirmación de vídeo mudo debe ser booleana")
    brief = get_brief(pid)
    duration = brief.get("requested_duration_seconds")
    if duration is not None and duration > MAX_CLIP_SECONDS and not data.get("allow_single_short_clip", False):
        raise ValueError("Wan solo genera un clip de hasta 5.0625 s en esta solicitud; guarda el encargo o acepta explícitamente un único clip corto")
    if brief.get("requirements", {}).get("sound", "").strip() and not data.get("accept_silent_output", False):
        raise ValueError("Wan entrega vídeo mudo; confirma por separado si quieres continuar sin audio")
