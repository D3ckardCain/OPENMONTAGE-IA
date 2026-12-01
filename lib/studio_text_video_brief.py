"""Project-scoped, non-generative brief persistence for local Wan T2V."""
from __future__ import annotations
import hashlib
import math
import re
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
        "version": "1.0", "original_request": "", "requested_duration_seconds": None, "storyboard": None,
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

def _segments(duration: float | None, authored: object = None, original: str = "", requirements: dict | None = None) -> list[dict]:
    """Validate user-edited/model-proposed scenes; never synthesize blank placeholders."""
    if duration is None:
        if authored:
            raise ValueError("Indica la duración solicitada antes de definir escenas")
        return []
    if authored is None:
        return []
    if not isinstance(authored, list) or len(authored) > 200:
        raise ValueError("El plan de escenas debe contener como máximo 200 tomas")
    sources = [original] + [value for value in (requirements or {}).values() if isinstance(value, str) and value]
    result = []
    start = 0.0
    allowed = {"duration_seconds", "description", "dialogue_text", "question", "answer", "shot_role", "source_quotes", "question_reason", "question_required"}
    for index, item in enumerate(authored):
        if not isinstance(item, dict) or set(item) - allowed:
            raise ValueError(f"Escena {index + 1}: campos no admitidos")
        length = _duration(item.get("duration_seconds"))
        if length is None or length > MAX_CLIP_SECONDS:
            raise ValueError(f"Escena {index + 1}: cada toma Wan debe durar como máximo {MAX_CLIP_SECONDS:.4f} s")
        description = _text(item.get("description", ""), f"scenes[{index}].description", MAX_REQUIREMENT_CHARS).strip()
        dialogue_text = _text(item.get("dialogue_text", ""), f"scenes[{index}].dialogue_text", 1000).strip()
        question = _text(item.get("question", ""), f"scenes[{index}].question", 1000).strip()
        answer = _text(item.get("answer", ""), f"scenes[{index}].answer", 1000).strip()
        quotes = item.get("source_quotes", [])
        if not isinstance(quotes, list) or len(quotes) > 4 or any(not isinstance(q, str) or not q or not any(q in source for source in sources) for q in quotes):
            raise ValueError(f"Escena {index + 1}: las citas deben aparecer literalmente en el encargo o sus requisitos")
        role = item.get("shot_role")
        if role is not None and role not in {"context", "detail", "action", "reaction", "transition", "closing"}:
            raise ValueError(f"Escena {index + 1}: tipo de toma no admitido")
        reason = _text(item.get("question_reason", ""), f"scenes[{index}].question_reason", 500).strip()
        required = item.get("question_required", bool(question))
        if type(required) is not bool:
            raise ValueError(f"Escena {index + 1}: indicador de aclaración no válido")
        status = "ready" if description and (not question or answer or not required) else "requires_clarification" if question and required and not answer else "requires_scene_authoring"
        row = {"index": index + 1, "start_seconds": round(start, 6),
               "end_seconds": round(start + length, 6), "duration_seconds": round(length, 6),
               "description": description or None, "dialogue_text": dialogue_text,
               "question": question, "answer": answer, "question_reason": reason, "question_required": required, "status": status}
        if role:
            row["shot_role"] = role
        if quotes:
            row["source_quotes"] = quotes
        result.append(row)
        start += length
    if result and abs(start - duration) > 0.01:
        raise ValueError("La suma de escenas debe coincidir con la duración solicitada")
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
    allowed = {"original_request", "requested_duration_seconds", "requirements", "acknowledgements", "scenes", "storyboard"}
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
    storyboard = data.get("storyboard")
    if storyboard is not None:
        expected_storyboard = {"method", "model", "source_prompt_sha256", "generated_at", "status"}
        if (not isinstance(storyboard, dict) or set(storyboard) != expected_storyboard
                or storyboard.get("method") != "ollama_local_json_schema"
                or not isinstance(storyboard.get("model"), str) or not storyboard["model"].strip()
                or storyboard.get("status") != "ready_for_review"
                or storyboard.get("source_prompt_sha256") != hashlib.sha256(original.encode("utf-8")).hexdigest()
                or not isinstance(storyboard.get("generated_at"), str)):
            raise ValueError("El storyboard no corresponde al texto fuente o no proviene del análisis local")
    segments = _segments(duration, data.get("scenes"), original, requirements)
    total = sum(float(row["duration_seconds"]) for row in segments)
    duration_matches = bool(segments) and duration is not None and abs(total - duration) <= 0.01
    scenes_ready = duration_matches and all(row.get("description") and (not row.get("question") or row.get("answer") or not row.get("question_required", True)) for row in segments)
    if scenes_ready:
        plan_status = "ready_for_scene_batch"
    elif any(row.get("status") == "requires_clarification" for row in segments):
        plan_status = "requires_clarification"
    elif segments:
        plan_status = "ready_for_review" if duration_matches else "duration_mismatch"
    else:
        plan_status = "local_model_required" if duration is not None else "duration_not_specified"
    brief = {
        "version": "1.0", "original_request": original,
        "requested_duration_seconds": duration,
        "duration_origin": "user_field" if duration is not None else "not_specified",
        "requirements": requirements, "acknowledgements": acknowledgements,
        "storyboard": storyboard,
        "technical_plan": {"status": plan_status,
                           "maximum_clip_seconds": MAX_CLIP_SECONDS, "segments": segments,
                           "duration_matches": duration_matches,
                           "scene_generation_available": scenes_ready,
                           "assembly_available": scenes_ready},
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

def dialogue_grounded(dialogue: str, sources: list[str]) -> bool:
    """Check that dialogue words occur in source order; punctuation may differ."""
    import unicodedata
    tokens = lambda value: re.findall(
        r"[^\W_]+(?:['’][^\W_]+)?",
        unicodedata.normalize("NFKC", value).casefold(),
    )
    wanted = tokens(dialogue)
    if not wanted:
        return not dialogue.strip()
    available = iter(token for source in sources for token in tokens(source))
    return all(any(found == word for found in available) for word in wanted)


def speech_requested(original: str) -> bool:
    value = original or ""
    return bool(
        re.search(r"\baudio\s*:", value, re.IGNORECASE)
        or re.search(
            r"\b(?:voz|hablar\w*|di[aá]logo|sincroniz\w*|lip[ -]?sync|"
            r"spoken\s+dialogue|talking|speaks)\b",
            value, re.IGNORECASE,
        )
    )


def extract_spoken_dialogue(original: str) -> list[str]:
    """Return literal text explicitly attached to Audio: markers; never invent speech."""
    pattern = re.compile(r"""(?is)\b(?:audio|texto\s+hablado|di[aá]logo|voz)\s*(?:[:：—-]\s*)?['"“‘](.+?)['"”’]""")
    return [match.group(1).strip() for match in pattern.finditer(original or "")
            if match.group(1).strip()]


def validate_generation(pid: str, data: dict, *, scene_batch: bool = False) -> None:
    """Validate duration and require quoted speech when the brief requests voice."""
    brief = get_brief(pid)
    duration = brief.get("requested_duration_seconds")
    if duration is not None and duration > MAX_CLIP_SECONDS:
        plan = brief.get("technical_plan", {})
        if not (scene_batch and plan.get("scene_generation_available") and plan.get("assembly_available")):
            raise ValueError("La duración supera un clip Wan; analiza y genera el plan completo de escenas")
    original = brief.get("original_request", "")
    requirements = brief.get("requirements", {})
    voice_source = "\n".join((original, requirements.get("sound", "")))
    saved_dialogue = any(
        scene.get("dialogue_text")
        for scene in brief.get("technical_plan", {}).get("segments", [])
    )
    if speech_requested(voice_source) and not extract_spoken_dialogue(voice_source) and not saved_dialogue:
        raise ValueError(
            "El encargo pide voz, pero no contiene diálogo literal marcado como Audio: «texto». "
            "No se inventó un guion ni se inició la generación."
        )
