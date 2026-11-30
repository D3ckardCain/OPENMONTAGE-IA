"""Local, source-grounded storyboard proposals for long Wan text-to-video requests."""
from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
import urllib.error
from typing import Any

from lib import production_studio as studio
from lib.studio_text_video_brief import MAX_CLIP_SECONDS, MAX_DURATION_SECONDS, MAX_REQUEST_CHARS, MAX_REQUIREMENT_CHARS, REQUIREMENTS

MAX_SCENES = 200
SHOT_ROLES = {
    "context": "Contexto", "detail": "Detalle", "action": "Acción",
    "reaction": "Reacción", "transition": "Transición", "closing": "Cierre",
}
_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["duration_seconds", "requirements", "scenes"],
    "properties": {
        "duration_seconds": {"type": "number", "minimum": 0.1, "maximum": MAX_DURATION_SECONDS},
        "requirements": {"type": "object", "additionalProperties": False,
                         "properties": {key: {"type": ["string", "null"]} for key in REQUIREMENTS}},
        "scenes": {"type": "array", "minItems": 1, "maxItems": MAX_SCENES, "items": {
            "type": "object", "additionalProperties": False,
            "required": ["duration_seconds", "shot_role", "source_quotes", "clarification"],
            "properties": {
                "duration_seconds": {"type": "number", "minimum": 0.1, "maximum": MAX_DURATION_SECONDS},
                "shot_role": {"type": "string", "enum": list(SHOT_ROLES)},
                "source_quotes": {"type": "array", "minItems": 1, "maxItems": 4,
                                  "items": {"type": "string", "minLength": 1, "maxLength": MAX_REQUEST_CHARS}},
                "clarification": {"type": ["object", "null"], "additionalProperties": False,
                                  "required": ["question", "reason", "required"],
                                  "properties": {
                                      "question": {"type": "string", "maxLength": 500},
                                      "reason": {"type": "string", "maxLength": 500},
                                      "required": {"type": "boolean"},
                                  }},
            },
        }},
    },
}


def availability() -> dict[str, Any]:
    config = studio.settings()
    selected = config.get("model", "")
    result = {"available": False, "model": selected or None, "selection": "configured",
              "runtime": "Ollama local", "requirements": []}
    try:
        response = studio.local_request(config["ollama_url"], "/api/tags", timeout=3)
        installed = [item.get("name") for item in response.get("models", []) if isinstance(item, dict)]
    except Exception as exc:
        result["requirements"].append(f"Ollama local no responde en {config['ollama_url']}: {type(exc).__name__}.")
        return result
    if selected and selected in installed:
        result["available"] = True
        return result
    gemma = next((name for name in installed if isinstance(name, str)
                  and name.partition(":")[0].casefold() == "gemma4"), None)
    if gemma:
        result.update(available=True, model=gemma, selection="auto_detected")
        return result
    if selected:
        result["requirements"].append(f"El modelo seleccionado «{selected}» no aparece instalado en Ollama.")
    else:
        result["requirements"].append("No hay un modelo local configurado y Ollama no informa un modelo Gemma 4 instalado.")
    return result


_GROUNDING_STOPWORDS = {
    "a", "al", "algo", "algun", "alguna", "algunos", "algunas", "como", "con", "de", "del",
    "el", "ella", "ellas", "ellos", "en", "entre", "es", "esta", "este", "esto", "la", "las",
    "lo", "los", "mas", "o", "para", "por", "que", "se", "sin", "su", "sus", "un", "una",
    "unas", "unos", "y", "the", "a", "an", "and", "as", "at", "by", "for", "from", "in",
    "into", "of", "on", "or", "the", "to", "with",
}


def _grounding_stems(value: str) -> set[str]:
    folded = "".join(char for char in unicodedata.normalize("NFKD", value.casefold())
                     if not unicodedata.combining(char))
    tokens = re.findall(r"[a-z0-9]+", folded)
    stems = set()
    suffixes = ("aciones", "imientos", "amiento", "imientos", "adoras", "adores", "acion",
                "acion", "mente", "ando", "iendo", "ados", "adas", "idos", "idas",
                "ado", "ada", "ido", "ida", "es", "os", "as", "s")
    for token in tokens:
        if token in _GROUNDING_STOPWORDS:
            continue
        stems.add(token)
        for suffix in suffixes:
            if token.endswith(suffix) and len(token) - len(suffix) >= 4:
                stems.add(token[:-len(suffix)])
    return stems


def _source(value: object, name: str, sources: list[str]) -> str:
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > MAX_REQUIREMENT_CHARS or "\\x00" in value:
        raise ValueError(f"Requisito local no válido: {name}")
    value = value.strip()
    if not value:
        return ""
    folded_value = " ".join(unicodedata.normalize("NFKD", value.casefold())
                            .encode("ascii", "ignore").decode("ascii").split())
    folded_sources = [" ".join(unicodedata.normalize("NFKD", source.casefold())
                               .encode("ascii", "ignore").decode("ascii").split()) for source in sources]
    exact = any(folded_value in source for source in folded_sources)
    candidate_terms = _grounding_stems(value)
    source_terms = set().union(*(_grounding_stems(source) for source in sources)) if sources else set()
    if not exact and (not candidate_terms or not candidate_terms.issubset(source_terms)):
        raise ValueError(f"El requisito «{name}» contiene palabras sin respaldo en el encargo; se rechazó para no inventar datos")
    return value


def _validate(raw: object, original: str, requested: float | None, existing: dict, model: str, method: str = "ollama_local_json_schema") -> dict:
    if not isinstance(raw, dict) or set(raw) != {"duration_seconds", "requirements", "scenes"}:
        raise ValueError("La respuesta local no coincide con el esquema de storyboard")
    duration = raw["duration_seconds"]
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not 0.1 <= duration <= MAX_DURATION_SECONDS:
        raise ValueError("El modelo local no propuso una duración válida")
    duration = float(duration)
    if requested is not None and abs(duration - requested) > 0.01:
        raise ValueError("El storyboard no coincide con la duración solicitada; el encargo original se conserva")
    sources = [original] + [value for value in existing.values() if isinstance(value, str) and value]
    supplied = raw["requirements"]
    if not isinstance(supplied, dict) or set(supplied) - set(REQUIREMENTS):
        raise ValueError("El modelo local devolvió requisitos desconocidos")
    requirements = {key: _source(supplied.get(key), key, sources) for key in REQUIREMENTS}
    requirements = {**requirements, **{key: existing[key] for key in REQUIREMENTS if existing.get(key)}}
    scenes_raw = raw["scenes"]
    expected_count = min(MAX_SCENES, max(1, math.ceil(duration / MAX_CLIP_SECONDS)))
    if not isinstance(scenes_raw, list) or len(scenes_raw) != expected_count:
        raise ValueError(f"El modelo local debe proponer exactamente {expected_count} escenas para cubrir la duración solicitada")
    scenes, cursor = [], 0.0
    for index, item in enumerate(scenes_raw, 1):
        if not isinstance(item, dict) or set(item) != {"duration_seconds", "shot_role", "source_quotes", "clarification"}:
            raise ValueError(f"Escena {index}: esquema no válido")
        length, role, quotes = item["duration_seconds"], item["shot_role"], item["source_quotes"]
        if (isinstance(length, bool) or not isinstance(length, (int, float))
                or not math.isfinite(length) or not 0.1 <= length <= MAX_DURATION_SECONDS):
            raise ValueError(f"Escena {index}: duración propuesta no válida")
        if role not in SHOT_ROLES or not isinstance(quotes, list) or not quotes:
            raise ValueError(f"Escena {index}: se requiere función visual y cita literal")
        for quote in quotes:
            if not isinstance(quote, str) or not quote.strip() or not any(quote in source for source in sources):
                raise ValueError(f"Escena {index}: cita que no aparece en el texto fuente o requisitos")
        clarification = item["clarification"]
        question = reason = ""
        required = False
        if clarification is not None:
            if (not isinstance(clarification, dict) or set(clarification) != {"question", "reason", "required"}
                    or not isinstance(clarification["question"], str) or not clarification["question"].strip()
                    or not isinstance(clarification["reason"], str) or not clarification["reason"].strip()
                    or type(clarification["required"]) is not bool):
                raise ValueError(f"Escena {index}: aclaración incompleta")
            question, reason, required = clarification["question"].strip(), clarification["reason"].strip(), clarification["required"]
        # Durations from local models are often rounded or exceed a clip limit.
        # Treat them as suggestions and distribute the requested total evenly.
        length = duration / expected_count
        description = f"{SHOT_ROLES[role]} basada en: " + " · ".join(f"«{quote.strip()}»" for quote in quotes)
        scenes.append({"index": index, "start_seconds": round(cursor, 6), "end_seconds": round(cursor + length, 6),
                       "duration_seconds": length, "description": description, "shot_role": role,
                       "source_quotes": quotes, "question": question, "question_reason": reason,
                       "question_required": required, "answer": "",
                       "status": "requires_clarification" if question and required else "ready"})
        cursor += length
    if abs(cursor - duration) > 0.01:
        raise ValueError("Las escenas no cubren la duración total solicitada")
    return {"target_duration_seconds": duration, "maximum_clip_seconds": MAX_CLIP_SECONDS,
            "requirements": requirements, "segments": scenes,
            "method": method, "model": model,
            "source_prompt_sha256": hashlib.sha256(original.encode("utf-8")).hexdigest(),
            "generated_at": studio.now(), "status": "ready_for_review", "editable": True,
            "source_prompt_preserved": True,
            "notice": "Propuesta editable del modelo local, anclada a citas verificables. No se inició Wan ni se renderizó."}


def _http_error_detail(error: urllib.error.HTTPError) -> str:
    try:
        body = error.read(4096).decode("utf-8", errors="replace")
        payload = json.loads(body)
        if isinstance(payload, dict):
            detail = payload.get("error") or payload.get("detail")
            if isinstance(detail, str) and detail.strip():
                return detail.strip()[:500]
    except Exception:
        pass
    return str(error)


def _decode_json_object(content: object) -> dict:
    """Accept JSON despite Markdown fences or brief prose from local models."""
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Ollama local devolvió contenido vacío")
    text = content.lstrip("\ufeff").strip()
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            decoded, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(decoded, dict):
            return decoded
    raise ValueError("La respuesta de Ollama no contiene un objeto JSON válido")


def propose(original: str, requested_duration: object, requirements: object) -> dict:
    if not isinstance(original, str) or not original.strip() or len(original) > MAX_REQUEST_CHARS or "\\x00" in original:
        raise ValueError(f"El encargo debe contener entre 1 y {MAX_REQUEST_CHARS} caracteres")
    if requested_duration is None:
        raise ValueError("Elige la duración total antes de proponer un storyboard")
    if isinstance(requested_duration, bool) or not isinstance(requested_duration, (int, float)) or not 0.1 <= requested_duration <= MAX_DURATION_SECONDS:
        raise ValueError("La duración solicitada no es válida")
    if not isinstance(requirements, dict) or set(requirements) - set(REQUIREMENTS):
        raise ValueError("Los requisitos del storyboard no son válidos")
    existing = {}
    for key in REQUIREMENTS:
        value = requirements.get(key, "")
        if not isinstance(value, str) or len(value) > MAX_REQUIREMENT_CHARS or "\\x00" in value:
            raise ValueError(f"Requisito no válido: {key}")
        existing[key] = value.strip()
    ready = availability()
    if not ready["available"]:
        raise RuntimeError("Storyboard local no disponible: " + " ".join(ready["requirements"]))
    config = studio.settings()
    model = ready["model"]
    count = min(MAX_SCENES, math.ceil(float(requested_duration) / MAX_CLIP_SECONDS)) if requested_duration else MAX_SCENES
    scene_count = max(1, count)
    schema = {**_SCHEMA, "properties": {**_SCHEMA["properties"], "scenes": {
        **_SCHEMA["properties"]["scenes"], "minItems": scene_count, "maxItems": scene_count}}}
    duration_note = (f"Duración total exacta elegida por el usuario: {requested_duration} segundos. "
                     f"Devuelve exactamente {scene_count} escenas. El editor distribuirá la duración total por igual "
                     "entre ellas para respetar el límite técnico de cada clip.")
    system = (
        "Eres un planificador editorial de OPENMONTAGE. Responde exclusivamente JSON conforme al esquema. "
        "No agregues personas, lugares, hechos, cifras, citas, acciones, afirmaciones médicas, medicamentos, dosis ni datos ausentes. "
        "Cada source_quotes debe ser una subcadena literal exacta de original_request o de un requisito proporcionado. "
        "No escribas prosa visual libre: el editor arma la descripción a partir de las citas y un rol de plano enumerado. "
        "Sugiere orden y roles de plano; la propuesta es editable y nunca ejecuta el generador. "
        "Formula como máximo una aclaración concreta por escena solo cuando cambie materialmente la fidelidad; explica por qué. "
        "En asuntos médicos pide una fuente para cualquier afirmación específica y no des consejo clínico. "
        "Reparte toda la duración entre escenas, cada una dentro del máximo técnico por solicitud Wan. " + duration_note
    )
    request_data = {"original_request": original, "requested_duration_seconds": requested_duration,
                    "user_requirements": existing, "maximum_seconds_per_scene": MAX_CLIP_SECONDS}
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": json.dumps(request_data, ensure_ascii=False)}]
    # Reserve enough context and output room for longer scene arrays.
    num_predict = min(8192, max(3072, scene_count * 256))
    num_ctx = min(32768, max(8192, num_predict + 4096, math.ceil(len(original) / 2) + scene_count * 256 + 2048))
    options = {"num_ctx": num_ctx, "num_predict": num_predict, "temperature": 0}
    method = "ollama_local_json_schema"
    try:
        response = studio.local_request(config["ollama_url"], "/api/chat", {
            "model": model, "stream": False, "keep_alive": 0, "format": schema,
            "options": options, "messages": messages,
        }, timeout=240)
    except urllib.error.HTTPError as error:
        detail = _http_error_detail(error)
        if error.code not in (400, 422, 500):
            raise RuntimeError(f"Ollama rechazó el análisis (HTTP {error.code}): {detail}") from error
        fallback_messages = [
            {"role": "system", "content": system + "\n\nDevuelve un único objeto JSON que cumpla exactamente este esquema: "
             + json.dumps(schema, ensure_ascii=False)},
            messages[1],
        ]
        try:
            response = studio.local_request(config["ollama_url"], "/api/chat", {
                "model": model, "stream": False, "keep_alive": 0, "format": "json",
                "options": options, "messages": fallback_messages,
            }, timeout=240)
            method = "ollama_local_json_mode_validated"
        except Exception as fallback_error:
            fallback_detail = (_http_error_detail(fallback_error) if isinstance(fallback_error, urllib.error.HTTPError)
                               else str(fallback_error))
            raise RuntimeError(
                f"Ollama no pudo analizar el encargo en modo de esquema ({detail}) ni en modo JSON ({fallback_detail}). "
                "Comprueba que Ollama haya cargado el modelo y que tenga memoria disponible."
            ) from fallback_error
    content = response.get("message", {}).get("content") if isinstance(response, dict) else None
    if not isinstance(content, str):
        raise ValueError("Ollama local no devolvió contenido para el storyboard")
    try:
        decoded = _decode_json_object(content)
    except ValueError:
        repair_system = (
            system
            + "\n\nREINTENTO OBLIGATORIO: la respuesta anterior no se pudo leer como JSON. "
              "Devuelve solo un objeto JSON válido, sin Markdown, comentarios ni explicación, "
              "con todas las claves y tipos exactos del esquema. No resumas ni omitas escenas. "
            + json.dumps(schema, ensure_ascii=False)
        )
        repair_options = {**options, "num_ctx": min(32768, max(options["num_ctx"], 8192)),
                          "num_predict": min(8192, max(options["num_predict"], 4096))}
        try:
            response = studio.local_request(config["ollama_url"], "/api/chat", {
                "model": model, "stream": False, "keep_alive": 0, "format": "json",
                "options": repair_options,
                "messages": [{"role": "system", "content": repair_system}, messages[1]],
            }, timeout=240)
        except Exception as retry_error:
            retry_detail = (_http_error_detail(retry_error) if isinstance(retry_error, urllib.error.HTTPError)
                            else str(retry_error))
            raise ValueError(
                f"Ollama devolvió JSON inválido; falló el reintento local en modo JSON: {retry_detail[:500]}"
            ) from retry_error
        retry_content = response.get("message", {}).get("content") if isinstance(response, dict) else None
        try:
            decoded = _decode_json_object(retry_content)
        except ValueError as retry_parse_error:
            finish = response.get("done_reason") if isinstance(response, dict) else None
            reason = f"; motivo de fin: {finish}" if finish else ""
            raise ValueError(
                "Ollama no produjo un objeto JSON válido tras un reintento con más espacio de salida"
                + reason + ". El texto del encargo se conserva y no se reutiliza ningún storyboard anterior."
            ) from retry_parse_error
        method = "ollama_local_json_repair_retry"
    return _validate(decoded, original, requested_duration, existing, model, method)
