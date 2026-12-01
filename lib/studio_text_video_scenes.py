"""Project-scoped Wan scene batches with durable receipts and no implicit retries."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import uuid
from pathlib import Path

from lib import production_studio as studio, studio_editor as editor
from lib import studio_text_to_video as clips
from lib.studio_text_video_brief import (MAX_CLIP_SECONDS, extract_spoken_dialogue, get_brief, speech_requested)

ACTIVE: dict[tuple[str, str], threading.Thread] = {}
ID_RE = re.compile(r"[a-f0-9]{32}")


def _dialogue_for_scenes(original: str, count: int) -> list[str]:
    lines = extract_spoken_dialogue(original)
    if not lines:
        return [""] * count
    if len(lines) == count:
        return lines
    words = " ".join(lines).split()
    return [" ".join(words[(i * len(words)) // count:((i + 1) * len(words)) // count])
            for i in range(count)]


def _folder(pid: str):
    project = studio.project_path(pid)
    editor.state(pid)
    folder = project / "artifacts" / "text_to_video"
    folder.resolve().relative_to(project.resolve())
    if folder.is_symlink():
        raise ValueError("No se permite una carpeta de recibos enlazada")
    return project, folder


def _paths(pid: str, batch_id: str):
    project, folder = _folder(pid)
    record = folder / f"scene-batch-{batch_id}.json"
    claim = folder / f"scene-batch-{batch_id}.claim"
    if record.is_symlink() or claim.is_symlink():
        raise ValueError("No se permiten registros enlazados")
    return project, folder, record, claim


def _read(project: Path, path: Path) -> dict:
    value = studio.read_json(path)
    if not isinstance(value, dict) or value.get("project_id") != project.name:
        raise ValueError("El recibo del lote no corresponde al proyecto")
    return value


def _write(path: Path, record: dict) -> None:
    record["updated_at"] = studio.now()
    studio.save_json(path, record)


def _safe_public(record: dict) -> dict:
    return {key: record.get(key) for key in (
        "request_id", "project_id", "state", "created_at", "updated_at",
        "completed_at", "error", "requested_duration_seconds", "scenes",
        "assembly_revision", "timeline",
    )}


def _validate(pid: str, data: dict) -> tuple[dict, list[dict]]:
    allowed = {"request_id", "scenes", "expected_revision", "accept_silent_output"}
    required = {"request_id", "scenes", "expected_revision"}
    if not isinstance(data, dict) or set(data) - allowed or not required <= set(data):
        raise ValueError("El lote requiere request_id, escenas explícitas y revisión del montaje")
    if "accept_silent_output" in data and type(data["accept_silent_output"]) is not bool:
        raise ValueError("El campo heredado accept_silent_output debe ser booleano")
    batch_id = data["request_id"]
    if not isinstance(batch_id, str) or not ID_RE.fullmatch(batch_id):
        raise ValueError("request_id debe ser un UUID hexadecimal de 32 caracteres")
    revision = data["expected_revision"]
    if type(revision) is not int or revision < 0:
        raise ValueError("La revisión del montaje debe ser un entero no negativo")
    brief = get_brief(pid)
    target = brief.get("requested_duration_seconds")
    if target is None or target <= MAX_CLIP_SECONDS:
        raise ValueError("Un lote de escenas requiere una duración solicitada superior a un clip Wan")
    raw = data["scenes"]
    if not isinstance(raw, list) or not 2 <= len(raw) <= 200:
        raise ValueError("Describe entre 2 y 200 escenas para generar un vídeo largo")
    voice_source = "\n".join((brief.get("original_request", ""), brief.get("requirements", {}).get("sound", "")))
    scene_dialogue = _dialogue_for_scenes(voice_source, len(raw))
    scenes = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict) or set(item) - {"duration_seconds", "description", "dialogue_text", "question", "answer", "question_required", "shot_role", "source_quotes", "question_reason"}:
            raise ValueError(f"Escena {index + 1}: campos no admitidos")
        duration = item.get("duration_seconds")
        if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not 0.1 <= duration <= MAX_CLIP_SECONDS:
            raise ValueError(f"Escena {index + 1}: la duración debe estar entre 0.1 y {MAX_CLIP_SECONDS:.4f} s")
        description = item.get("description")
        dialogue_text = item.get("dialogue_text") or scene_dialogue[index]
        if not dialogue_text:
            scene_lines = extract_spoken_dialogue(str(description or ""))
            dialogue_text = scene_lines[0] if scene_lines else ""
        if not isinstance(dialogue_text, str) or len(dialogue_text) > 1000 or "\x00" in dialogue_text:
            raise ValueError(f"Escena {index + 1}: texto hablado no válido")
        dialogue_text = dialogue_text.strip()
        question = item.get("question", "")
        answer = item.get("answer", "")
        question_required = item.get("question_required", bool(question))
        shot_role = item.get("shot_role")
        source_quotes = item.get("source_quotes", [])
        question_reason = item.get("question_reason", "")
        if shot_role is not None and shot_role not in {"context", "detail", "action", "reaction", "transition", "closing"}:
            raise ValueError(f"Escena {index + 1}: tipo de toma no admitido")
        if (not isinstance(source_quotes, list) or len(source_quotes) > 4
                or any(not isinstance(quote, str) or len(quote) > 12000 for quote in source_quotes)):
            raise ValueError(f"Escena {index + 1}: citas de origen no válidas")
        if not isinstance(question_reason, str) or len(question_reason) > 500:
            raise ValueError(f"Escena {index + 1}: motivo de aclaración no válido")
        if not isinstance(description, str) or not description.strip() or len(description) > clips.MAX_PROMPT_CHARS:
            raise ValueError(f"Escena {index + 1}: escribe una descripción explícita de hasta 2000 caracteres")
        if not isinstance(question, str) or len(question) > 1000 or not isinstance(answer, str) or len(answer) > 1000:
            raise ValueError(f"Escena {index + 1}: pregunta o respuesta no válida")
        if type(question_required) is not bool:
            raise ValueError(f"Escena {index + 1}: indicador de aclaración no válido")
        if question.strip() and question_required and not answer.strip():
            raise ValueError(f"Escena {index + 1}: responde la pregunta pendiente en opciones avanzadas antes de generar")
        scenes.append({"index": index + 1, "duration_seconds": round(float(duration), 6),
                       "description": description.strip(), "question": question.strip(),
                       "answer": answer.strip(), "dialogue_text": dialogue_text,
                       "question_required": question_required, "state": "pending",
                       **({"shot_role": shot_role} if shot_role else {}),
                       "source_quotes": source_quotes, "question_reason": question_reason.strip(),
                       "request_id": uuid.uuid4().hex})
    if speech_requested(voice_source) and not any(scene.get("dialogue_text") for scene in scenes):
        raise ValueError("La propuesta no contiene texto hablado por escena. Escribe el diálogo en «Texto hablado» y guarda la propuesta.")
    if abs(sum(item["duration_seconds"] for item in scenes) - float(target)) > 0.01:
        raise ValueError("La suma de las escenas debe coincidir con la duración solicitada")
    saved = brief.get("technical_plan", {}).get("segments", [])
    if len(saved) != len(scenes):
        raise ValueError("Guarda el plan completo de escenas antes de iniciar el lote")
    for index, (submitted, persisted) in enumerate(zip(scenes, saved), 1):
        if (abs(submitted["duration_seconds"] - float(persisted.get("duration_seconds", 0))) > 0.000001 or
                submitted["description"] != persisted.get("description") or
                submitted["dialogue_text"] != persisted.get("dialogue_text", "") or
                submitted["question"] != (persisted.get("question") or "") or
                submitted["answer"] != (persisted.get("answer") or "") or
                submitted["question_required"] != bool(persisted.get("question_required", bool(persisted.get("question")))) or
                submitted.get("shot_role") != persisted.get("shot_role") or
                submitted.get("source_quotes", []) != persisted.get("source_quotes", []) or
                submitted.get("question_reason", "") != persisted.get("question_reason", "")):
            raise ValueError(f"Escena {index}: guarda el plan antes de generar")
        _prompt(brief, submitted)
    return brief, scenes


def _validate_mount(pid: str, scenes: list[dict], target: float, revision: int) -> None:
    current = editor.state(pid)
    if current.get("revision") != revision:
        raise editor.Conflict("El montaje cambió antes de iniciar. Guarda el plan sobre la revisión actual.")
    edl = current.get("edit_decisions", {})
    if len(edl.get("sources", {})) + len(scenes) > 200:
        raise ValueError("El proyecto alcanzaría el límite local de 200 fuentes; reduce las tomas")
    if len(edl.get("cuts", [])) + len(edl.get("audio_tracks", [])) + len(scenes) > 200:
        raise ValueError("El montaje alcanzaría el límite local de 200 clips; reduce las tomas")
    if editor.duration(edl) + float(target) > 7200:
        raise ValueError("El montaje superaría el límite local de dos horas")


def list_batches(pid: str) -> list[dict]:
    project, folder = _folder(pid)
    if not folder.is_dir():
        return []
    results = []
    for path in folder.glob("scene-batch-*.json"):
        match = re.fullmatch(r"scene-batch-([a-f0-9]{32})\.json", path.name)
        if not match or path.is_symlink():
            continue
        try:
            results.append(status(pid, match.group(1)))
        except (OSError, ValueError, FileNotFoundError):
            continue
    return sorted(results, key=lambda item: item.get("created_at") or "", reverse=True)[:200]


def create(pid: str, data: dict) -> dict:
    brief, scenes = _validate(pid, data)
    batch_id = data["request_id"]
    project, folder, record_path, claim = _paths(pid, batch_id)
    fingerprint = hashlib.sha256(json.dumps({
        "original_request": brief["original_request"],
        "requested_duration_seconds": brief["requested_duration_seconds"],
        "requirements": brief.get("requirements", {}),
        "scenes": [{k: scene.get(k) for k in ("duration_seconds", "description", "question", "answer", "dialogue_text",
                                                "question_required", "shot_role", "source_quotes", "question_reason")} for scene in scenes],
    }, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    with studio.LOCK:
        if record_path.exists():
            previous = _read(project, record_path)
            if previous.get("fingerprint") != fingerprint:
                raise editor.Conflict("request_id ya corresponde a otro lote de escenas")
            return {**_safe_public(previous), "reused_request": True}
        if claim.exists():
            raise editor.Conflict("El lote tiene una reserva previa; consulta su estado antes de reintentar")
    _validate_mount(pid, scenes, brief["requested_duration_seconds"], data["expected_revision"])
    # A retry first recovers its durable receipt and never depends on a new preflight.
    ready = clips.availability(pid)
    if ready.get("available") is not True:
        raise clips.GenerationUnavailable(ready.get("reason") or "Preflight Wan 2.2 no disponible")
    if any(scene.get("dialogue_text") for scene in scenes):
        speech_ready = clips.speech_availability()
        if speech_ready.get("available") is not True:
            raise clips.GenerationUnavailable(speech_ready.get("reason") or "La cadena local de voz y sincronización no está disponible")
    with studio.LOCK:
        if ACTIVE:
            raise editor.Conflict("Ya hay un lote Wan activo; consulta su recibo.")
        if clips.ACTIVE:
            raise editor.Conflict("Hay una solicitud Wan activa; consulta su recibo.")
        if record_path.exists():
            previous = _read(project, record_path)
            if previous.get("fingerprint") != fingerprint:
                raise editor.Conflict("request_id ya corresponde a otro lote de escenas")
            return {**_safe_public(previous), "reused_request": True}
        if claim.exists():
            raise editor.Conflict("El lote tiene una reserva previa; consulta su estado antes de reintentar")
        _validate_mount(pid, scenes, brief["requested_duration_seconds"], data["expected_revision"])
        folder.mkdir(parents=True, exist_ok=True)
        with claim.open("x", encoding="utf-8") as stream:
            json.dump({"request_id": batch_id, "project_id": pid}, stream)
        record = {
            "request_id": batch_id, "project_id": pid, "fingerprint": fingerprint,
            "state": "queued", "created_at": studio.now(),
            "requested_duration_seconds": brief["requested_duration_seconds"],
            "expected_revision": data["expected_revision"],
            "accept_silent_output": data.get("accept_silent_output", False),
            "scenes": scenes, "timeline": None,
        }
        studio.save_json(record_path, record)
        thread = threading.Thread(target=_run, args=(pid, batch_id, record_path),
                                  name=f"wan-scenes-{batch_id[:8]}", daemon=True)
        ACTIVE[(pid, batch_id)] = thread
        try:
            thread.start()
        except Exception:
            ACTIVE.pop((pid, batch_id), None)
            claim.unlink(missing_ok=True)
            record.update(state="failed", error="No se pudo iniciar el trabajador local")
            studio.save_json(record_path, record)
            raise
    return {**_safe_public(record), "reused_request": False}


def status(pid: str, batch_id: str) -> dict:
    if not isinstance(batch_id, str) or not ID_RE.fullmatch(batch_id):
        raise ValueError("Identificador de lote no válido")
    project, _, record_path, claim = _paths(pid, batch_id)
    with studio.LOCK:
        if not record_path.is_file():
            if claim.exists():
                return {"request_id": batch_id, "project_id": pid, "state": "uncertain",
                        "error": "Existe una reserva sin recibo; no se repetirá ninguna escena."}
            raise FileNotFoundError("Lote de escenas no encontrado")
        record = _read(project, record_path)
        if record.get("request_id") != batch_id:
            raise ValueError("El recibo no corresponde al lote")
        if record.get("state") in ("queued", "generating", "assembling") and (pid, batch_id) not in ACTIVE:
            record.update(state="uncertain", error="El proceso del lote dejó de informar. Consulta recibos de cada escena; no se reenvían automáticamente.")
            _write(record_path, record)
        return _safe_public(record)


def _prompt(brief: dict, scene: dict) -> str:
    # Extrae audio y sincronización labial de storyboards guardados anteriormente.
    description = re.sub(r"""(?is)\b(?:audio|texto\s+hablado|di[aá]logo|voz)\s*(?:[:：—-]\s*)?['"“‘].*?['"”’]""", "", scene["description"])
    description = re.sub(r"(?i)movimientos? de labios[^.]*\.?", "", description)
    description = re.sub(r"(?i)sincronizados? con la voz[^.]*\.?", "", description)
    description = re.sub(r"(?i)audio\s*:[^.]*\.?", "", description)
    # Wan T2V solo recibe instrucciones visuales. El encargo original puede
    # incluir diálogo/audio y no debe convertirse en texto, carteles o bocas.
    parts = [
        "Vídeo cinematográfico fotorrealista vertical 9:16. Plano medio estable, "
        "persona encuadrada de cintura/pecho hacia arriba y centrada, rostro de "
        "tamaño natural, misma persona, ropa, iluminación y fondo de estudio en "
        "todas las escenas. Mantener composición y distancia de cámara; sin "
        "primerísimos planos, sin bocas exageradas, sin texto, letras, subtítulos, "
        "carteles, logotipos, postales, collage ni pantalla dividida. "
        "Representar solo la acción visual descrita.",
        f"Escena {scene['index']}: {description.strip()}",
    ]
    requirements = brief.get("requirements", {})
    for label, key in (("Persona", "protagonist"), ("Acción", "action"),
                       ("Lugar", "place"), ("Apariencia", "appearance")):
        value = requirements.get(key, "").strip()
        if value:
            parts.append(f"{label}: {value}")
    prompt = "\n".join(parts)
    if len(prompt) > clips.MAX_PROMPT_CHARS:
        raise ValueError(f"La escena {scene['index']} supera el límite de prompt de Wan")
    return prompt


def _run(pid: str, batch_id: str, record_path: Path) -> None:
    key = (pid, batch_id)
    _, _, _, claim = _paths(pid, batch_id)
    try:
        with studio.LOCK:
            record = _read(studio.project_path(pid), record_path)
            record["state"] = "generating"
            _write(record_path, record)
        brief = get_brief(pid)
        for index in range(len(record["scenes"])):
            with studio.LOCK:
                record = _read(studio.project_path(pid), record_path)
                scene = record["scenes"][index]
                if scene["state"] == "completed":
                    continue
                scene["state"] = "queued"
                _write(record_path, record)
            try:
                clips.start(pid, {
                    "prompt": _prompt(brief, scene),
                    "request_id": scene["request_id"],
                    "dialogue_text": scene.get("dialogue_text") or None,
                    "duration_seconds": scene["duration_seconds"],
                    "seed": int(batch_id[:12], 16) + 1,
                    "allow_single_short_clip": False,
                    "accept_silent_output": record["accept_silent_output"],
                }, scene_batch=True)
            except Exception as exc:
                with studio.LOCK:
                    record = _read(studio.project_path(pid), record_path)
                    record["scenes"][index].update(state="failed", error=str(exc)[:1000])
                    record.update(state="failed", error=f"Escena {index + 1}: {str(exc)[:1000]}")
                    _write(record_path, record)
                return
            while True:
                child = clips.status(pid, scene["request_id"])
                with studio.LOCK:
                    record = _read(studio.project_path(pid), record_path)
                    row = record["scenes"][index]
                    row["state"] = child.get("state", "unknown")
                    row["error"] = child.get("error")
                    _write(record_path, record)
                if child.get("state") == "completed":
                    break
                if child.get("state") not in ("queued", "running"):
                    with studio.LOCK:
                        record = _read(studio.project_path(pid), record_path)
                        record.update(state="uncertain" if child.get("state") in ("uncertain", "interrupted") else "failed",
                                      error=f"Escena {index + 1}: {child.get('error') or child.get('state')}")
                        _write(record_path, record)
                    return
                time.sleep(1)
        with studio.LOCK:
            record = _read(studio.project_path(pid), record_path)
            record["state"] = "assembling"
            _write(record_path, record)
        try:
            _assemble(pid, batch_id, record["expected_revision"], record_path)
        except editor.Conflict as exc:
            with studio.LOCK:
                record = _read(studio.project_path(pid), record_path)
                record.update(state="assembly_required", error=str(exc)[:1000])
                _write(record_path, record)
    except Exception as exc:
        with studio.LOCK:
            try:
                record = _read(studio.project_path(pid), record_path)
                record.update(state="failed", error=str(exc)[:2000])
                _write(record_path, record)
            except Exception:
                pass
    finally:
        with studio.LOCK:
            ACTIVE.pop(key, None)
            try:
                latest = _read(studio.project_path(pid), record_path)
                if latest.get("state") not in ("uncertain",):
                    claim.unlink(missing_ok=True)
            except Exception:
                pass


def _assemble(pid: str, batch_id: str, expected_revision: int, record_path: Path) -> dict:
    project, _, _, _ = _paths(pid, batch_id)
    with studio.LOCK:
        record = _read(project, record_path)
        if record.get("state") == "completed" and record.get("timeline"):
            return _safe_public(record)
        if any(scene.get("state") != "completed" for scene in record["scenes"]):
            raise ValueError("No todas las escenas tienen un recibo completado")
        scenes = [dict(scene) for scene in record["scenes"]]
    items = []
    for scene in scenes:
        result = clips.status(pid, scene["request_id"])
        if result.get("state") != "completed":
            raise ValueError(f"Escena {scene['index']} no tiene un MP4 válido")
        relative = f"medios_generados/wan-t2v-{scene['request_id']}.mp4"
        items.append({"path": relative, "duration_seconds": scene["duration_seconds"]})
    # Do not hold the studio lock while editor.guard acquires its project lock.
    edit_result = editor.register_generated_batch_and_add(pid, items, expected_revision, batch_id)
    timeline = {"edit": edit_result}
    with studio.LOCK:
        record = _read(project, record_path)
        record.update(state="completed", completed_at=studio.now(), timeline=timeline,
                      assembly_revision=edit_result["revision"])
        _write(record_path, record)
        return _safe_public(record)


def assemble(pid: str, batch_id: str, expected_revision: int) -> dict:
    if type(expected_revision) is not int or expected_revision < 0:
        raise ValueError("La revisión debe ser un entero no negativo")
    project, _, record_path, _ = _paths(pid, batch_id)
    with studio.LOCK:
        if not record_path.is_file():
            raise FileNotFoundError("Lote de escenas no encontrado")
        record = _read(project, record_path)
        if record.get("state") == "completed" and record.get("timeline"):
            return _safe_public(record)
        if record.get("state") not in ("assembling", "assembly_required"):
            raise editor.Conflict("El lote todavía no está listo para ensamblar")
    return _assemble(pid, batch_id, expected_revision, record_path)
