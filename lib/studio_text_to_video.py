"""Project-scoped Wan 2.2 T2V jobs through the existing local ComfyUI tool."""
from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import tempfile
import wave
import uuid
from datetime import datetime, timezone
from pathlib import Path

from lib import production_studio as studio, studio_editor as editor
from lib.studio_text_video_brief import extract_spoken_dialogue, get_brief, speech_requested, validate_generation

ACTIVE: dict[tuple[str, str], threading.Thread] = {}
MAX_PROMPT_CHARS = 2000
PROFILE = "wan22-14b-t2v-4step"


class GenerationUnavailable(RuntimeError):
    """Local ComfyUI or its Wan T2V model stack is not available."""


SPEECH_VOICE_ID = "es_ES-sharvard-medium"


def speech_availability() -> dict:
    """Check local Spanish Piper and MuseTalk without downloading or loading weights."""
    from lib.studio_piper import catalog
    voice = next((item for item in catalog() if item.get("id") == SPEECH_VOICE_ID), None)
    if not voice or not voice.get("available") or voice.get("blocked"):
        return {"available": False, "reason": f"Falta la voz española local Piper {SPEECH_VOICE_ID} o está bloqueada."}
    speakers = voice.get("speakers") or {"default": 0}
    speaker_ids = sorted({value for value in speakers.values()
                          if type(value) is int and value >= 0})
    if not speaker_ids:
        return {"available": False, "reason": "Piper no informa un hablante válido para la voz española."}
    from tools.avatar.musetalk_lip_sync import MuseTalkLipSync
    report = MuseTalkLipSync().diagnose()
    if not report.get("available"):
        reasons = "; ".join(report.get("reasons", []))
        return {"available": False, "reason": "MuseTalk local no está listo: " + reasons}
    return {"available": True, "voice": SPEECH_VOICE_ID, "speaker_id": speaker_ids[0],
            "lip_sync_model": report.get("model_variant", "MuseTalk local")}


def _wan_resolution(pid: str) -> tuple[int, int]:
    ratio = editor.state(pid).get("edit_decisions", {}).get("output", {}).get("ratio", "16:9")
    return {
        "16:9": (832, 480), "9:16": (480, 832),
        "1:1": (640, 640), "4:5": (640, 800),
    }.get(ratio, (832, 480))


def _speech_audio(pid: str, request_id: str, dialogue_text: str,
                  duration: float, voice: dict, artifact_dir: Path) -> Path:
    """Synthesize the exact quoted dialogue and pad silence to the scene duration."""
    import hashlib
    from lib import studio_piper

    piper_id = hashlib.sha256((request_id + ":piper").encode("ascii")).hexdigest()[:32]
    preview = studio_piper.preview(pid, {
        "request_id": piper_id, "voice": voice["voice"],
        "speaker_id": voice["speaker_id"], "text": dialogue_text,
    })
    project = studio.project_path(pid)
    source = Path(preview.get("output") or (project / preview["relative_path"])).resolve()
    source.relative_to(project.resolve())
    if not source.is_file() or source.is_symlink():
        raise ValueError("Piper no produjo un WAV local verificable")
    temp = tempfile.NamedTemporaryFile(prefix=request_id + "-voice-", suffix=".wav",
                                       dir=artifact_dir, delete=False)
    padded_path = Path(temp.name)
    temp.close()
    try:
        with wave.open(str(source), "rb") as reader:
            params = reader.getparams()
            audio = reader.readframes(reader.getnframes())
        if params.comptype != "NONE" or params.framerate <= 0 or params.nchannels <= 0 or params.sampwidth <= 0:
            raise ValueError("Piper produjo un formato WAV que MuseTalk no admite")
        frame_width = params.nchannels * params.sampwidth
        frames = len(audio) // frame_width
        max_frames = int(duration * params.framerate)
        if frames <= 0 or frames > max_frames:
            seconds = frames / params.framerate if params.framerate else 0
            raise ValueError(
                f"El diálogo de la escena dura {seconds:.2f} s y no cabe en sus {duration:.2f} s; "
                "reduce el texto o aumenta la duración antes de generar."
            )
        silence_frames = max_frames - frames
        with wave.open(str(padded_path), "wb") as writer:
            writer.setparams(params)
            writer.writeframes(audio + (b"\x00" * silence_frames * frame_width))
        return padded_path
    except Exception:
        padded_path.unlink(missing_ok=True)
        raise


def _request_id(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{32}", value):
        raise ValueError("request_id debe ser un UUID hexadecimal de 32 caracteres")
    return value


def _paths(pid: str, request_id: str):
    project = studio.project_path(pid)
    folder = project / "artifacts" / "text_to_video"
    folder.resolve().relative_to(project.resolve())
    output_dir = project / "medios_generados"
    output_dir.resolve().relative_to(project.resolve())
    if folder.is_symlink() or output_dir.is_symlink():
        raise ValueError("No se permiten carpetas enlazadas para trabajos de vídeo")
    record = folder / f"{request_id}.json"
    claim = folder / f"{request_id}.claim"
    output = output_dir / f"wan-t2v-{request_id}.mp4"
    if record.is_symlink() or claim.is_symlink() or output.is_symlink():
        raise ValueError("No se permiten archivos enlazados en el trabajo")
    output.resolve().relative_to(project.resolve())
    return project, folder, record, claim, output


def _public(record: dict) -> dict:
    result = {key: record.get(key) for key in (
        "request_id", "project_id", "state", "profile", "prompt_chars",
        "stage", "created_at", "started_at", "updated_at", "completed_at", "error", "prompt_id",
        "queue_position", "audio_verified",
    )}
    if not result.get("stage"):
        result["stage"] = {
            "queued": "queued", "running": "generating", "completed": "completed",
            "failed": "error", "invalid": "error", "uncertain": "uncertain",
            "interrupted": "uncertain",
        }.get(record.get("state"), "preparing")
    try:
        started = datetime.fromisoformat(str(record.get("started_at") or record.get("created_at")).replace("Z", "+00:00"))
        ended_value = record.get("completed_at")
        ended = datetime.fromisoformat(str(ended_value).replace("Z", "+00:00")) if ended_value else datetime.now(timezone.utc)
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        if ended.tzinfo is None:
            ended = ended.replace(tzinfo=timezone.utc)
        result["elapsed_seconds"] = max(0, int((ended - started).total_seconds()))
    except (TypeError, ValueError, OverflowError):
        pass
    progress = record.get("progress")
    if isinstance(progress, dict):
        value, maximum = progress.get("value"), progress.get("max")
        if (isinstance(value, (int, float)) and not isinstance(value, bool) and
                isinstance(maximum, (int, float)) and not isinstance(maximum, bool) and
                math.isfinite(value) and math.isfinite(maximum) and maximum > 0 and
                0 <= value <= maximum):
            result["progress"] = {"value": value, "max": maximum,
                                  "percent": round(value * 100 / maximum, 1)}
    if record.get("state") == "completed":
        result["video_url"] = f"/api/studio/editor/{record['project_id']}/text-to-video/requests/{record['request_id']}/video"
        result["bytes"] = record.get("bytes")
        result["model"] = record.get("model")
    return result


def _record_comfy_event(pid: str, request_id: str, record_path: Path, data: dict) -> None:
    """Persist authoritative ComfyUI queue, execution and sampling events."""
    if not isinstance(data, dict):
        return
    event = data.get("event")
    value, maximum = data.get("value"), data.get("max")
    valid_progress = (
        isinstance(value, (int, float)) and not isinstance(value, bool) and
        isinstance(maximum, (int, float)) and not isinstance(maximum, bool) and
        math.isfinite(value) and math.isfinite(maximum) and maximum > 0 and
        0 <= value <= maximum
    )
    if event not in {"queued", "executing", "execution_complete"} and not valid_progress:
        return
    key = (pid, request_id)
    with studio.LOCK:
        if key not in ACTIVE or not record_path.is_file():
            return
        try:
            record = _read_record(studio.project_path(pid), record_path)
        except (OSError, ValueError):
            return
        if record.get("state") not in {"queued", "running"}:
            return
        if event == "queued":
            record.update(state="queued", stage="queued")
            position = data.get("position")
            if isinstance(position, int) and not isinstance(position, bool) and position >= 0:
                record["queue_position"] = position
        elif event == "execution_complete":
            record.update(state="running", stage="saving")
        elif event == "executing" or valid_progress:
            record.update(state="running", stage="generating")
            record.pop("queue_position", None)
        prompt_id = data.get("prompt_id")
        if isinstance(prompt_id, str) and prompt_id:
            record["prompt_id"] = prompt_id
        if valid_progress:
            record["progress"] = {"value": value, "max": maximum}
        record["updated_at"] = studio.now()
        studio.save_json(record_path, record)


def _read_record(project: Path, record_path: Path) -> dict:
    try:
        value = studio.read_json(record_path)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("Registro de generación ilegible; no se reenvía el trabajo") from exc
    if not isinstance(value, dict) or value.get("project_id") != project.name:
        raise ValueError("Registro de generación inválido")
    return value


def status(pid: str, request_id: str) -> dict:
    key = _request_id(request_id)
    project, _, record_path, claim, output = _paths(pid, key)
    with studio.LOCK:
        if not record_path.is_file():
            if claim.exists():
                return {"request_id": key, "project_id": pid, "state": "interrupted",
                        "error": "Hay una reserva sin recibo; consulta ComfyUI antes de reintentar."}
            raise FileNotFoundError("Trabajo de texto a vídeo no encontrado")
        record = _read_record(project, record_path)
        if record.get("request_id") != key:
            raise ValueError("El registro no corresponde al request_id")
        if record.get("state") in ("queued", "running") and (pid, key) not in ACTIVE:
            record.update(state="interrupted", updated_at=studio.now(),
                          error="Studio dejó de informar este trabajo; no se reenvía automáticamente.")
            studio.save_json(record_path, record)
        if record.get("state") == "completed":
            relative = record.get("relative_path")
            if relative != f"medios_generados/wan-t2v-{key}.mp4" or output.is_symlink() or not output.is_file():
                record.update(state="invalid", error="No se encontró el MP4 registrado dentro del proyecto.")
                studio.save_json(record_path, record)
            elif output.stat().st_size != record.get("bytes") or output.stat().st_size <= 0:
                record.update(state="invalid", error="El MP4 cambió desde que se completó el trabajo.")
                studio.save_json(record_path, record)
        return _public(record)


def video_path(pid: str, request_id: str) -> Path:
    value = status(pid, request_id)
    if value.get("state") != "completed":
        raise editor.Conflict("El vídeo no está completado")
    _, _, _, _, output = _paths(pid, request_id)
    return output


def completed_results(pid: str) -> list[dict]:
    """List only validated completed receipts for this project, excluding registered media."""
    project = studio.project_path(pid)
    current = editor.state(pid)
    registered = {
        source.get("path") for source in current.get("edit_decisions", {}).get("sources", {}).values()
    }
    folder = project / "artifacts" / "text_to_video"
    if folder.is_symlink():
        raise ValueError("No se permite una carpeta de recibos enlazada")
    if not folder.is_dir():
        return []
    results = []
    for record_path in sorted(folder.glob("*.json"), key=lambda item: item.name, reverse=True)[:200]:
        if record_path.is_symlink() or not re.fullmatch(r"[a-f0-9]{32}\.json", record_path.name):
            continue
        request_id = record_path.stem
        try:
            receipt = _read_record(project, record_path)
            if receipt.get("request_id") != request_id or receipt.get("project_id") != pid:
                continue
            result = status(pid, request_id)
        except (OSError, ValueError, FileNotFoundError):
            continue
        if result.get("state") != "completed":
            continue
        expected_relative = f"medios_generados/wan-t2v-{request_id}.mp4"
        if receipt.get("relative_path") != expected_relative or expected_relative in registered:
            continue
        results.append({
            "request_id": request_id,
            "label": "Vídeo generado · Wan 2.2",
            "model": result.get("model"),
            "bytes": result.get("bytes"),
            "completed_at": result.get("completed_at"),
            "video_url": result["video_url"],
        })
    return results


def add_to_timeline(pid: str, request_id: str, expected_revision: int) -> dict:
    """Resolve the media path from the validated receipt; accept no browser-supplied path."""
    result = status(pid, request_id)
    if result.get("state") != "completed":
        raise editor.Conflict("El recibo no tiene un MP4 completado válido")
    project, _, _, _, output = _paths(pid, request_id)
    relative = output.relative_to(project).as_posix()
    edit = editor.register_generated_and_add(pid, relative, expected_revision)
    return {"source_id": edit["source_id"], "clip_id": edit["clip_id"], "edit": edit}


def _preflight(tool):
    from lib.model_adapters import configuration
    from lib.wan_presets import config as wan_config
    from tools.video.comfyui_video import _REQUIRED_MODELS_T2V

    configured = configuration("wan")
    if configured.get("preset") != PROFILE:
        raise GenerationUnavailable("El perfil local Wan 2.2 T2V 14B de 4 pasos no está seleccionado")
    expected = wan_config(PROFILE)
    workflow_path = configured.get("workflow_path")
    if (not isinstance(workflow_path, str) or
            Path(workflow_path).resolve() != Path(expected["workflow_path"]).resolve() or
            configured.get("output_node") != expected["output_node"] or
            not Path(workflow_path).is_file()):
        raise GenerationUnavailable("El workflow Wan 2.2 T2V configurado no coincide con el perfil local o no está disponible")
    try:
        available = tool._client.is_available()
    except Exception as exc:
        raise GenerationUnavailable(f"No se pudo consultar ComfyUI local: {exc}") from exc
    if not available:
        raise GenerationUnavailable(tool._client.unavailable_reason())
    try:
        _, missing = tool._client.check_models(_REQUIRED_MODELS_T2V)
    except Exception as exc:
        raise GenerationUnavailable(f"ComfyUI respondió al estado, pero no se pudieron consultar los modelos: {exc}") from exc
    if missing:
        raise GenerationUnavailable("ComfyUI no informa estos modelos Wan T2V: " + ", ".join(missing))
    return str(Path(workflow_path).resolve())


def availability(pid: str, tool=None) -> dict:
    """Read-only, project-scoped readiness check; it never queues a ComfyUI prompt."""
    editor.state(pid)
    try:
        if tool is None:
            from tools.video.comfyui_video import ComfyUIVideo
            tool = ComfyUIVideo()
        workflow_path = _preflight(tool)
    except GenerationUnavailable as exc:
        return {"available": False, "profile": PROFILE, "reason": str(exc)}
    return {
        "available": True,
        "profile": PROFILE,
        "workflow": Path(workflow_path).name,
        "required_models": 6,
    }


def _run(pid: str, request_id: str, prompt: str, tool, record_path: Path, output: Path):
    key = (pid, request_id)
    padded_audio = None
    raw_output = output
    try:
        with studio.LOCK:
            record = _read_record(studio.project_path(pid), record_path)
            started_at = record.get("started_at") or studio.now()
            record.update(state="running" if record.get("dialogue_text") else "queued",
                          stage="synthesizing_voice" if record.get("dialogue_text") else "queued",
                          started_at=started_at, updated_at=studio.now())
            studio.save_json(record_path, record)
        dialogue_text = record.get("dialogue_text") or ""
        if dialogue_text:
            raw_output = record_path.parent / f"{request_id}-wan-source.mp4"
            if raw_output.exists() or raw_output.is_symlink():
                raise ValueError("Ya existe un video fuente para esta solicitud; no se sobrescribirá")
            padded_audio = _speech_audio(
                pid, request_id, dialogue_text, float(record["duration_seconds"]),
                record["voice_profile"], record_path.parent,
            )
        with studio.LOCK:
            record = _read_record(studio.project_path(pid), record_path)
            record.update(state="running", stage="generating_video", updated_at=studio.now())
            studio.save_json(record_path, record)
        tool._status_callback = lambda data: _record_comfy_event(pid, request_id, record_path, data)
        width, height = _wan_resolution(pid)
        inputs = {
            "operation": "text_to_video",
            "model_family": "wan2.2",
            "prompt": prompt,
            "width": width, "height": height,
            "output_path": str(raw_output),
            "wan_workflow_path": record.get("workflow_path"),
        }
        if record.get("seed") is not None:
            inputs["seed"] = record["seed"]
        result = tool.execute(inputs)
        data = getattr(result, "data", {}) or {}
        if not getattr(result, "success", False):
            prompt_id = data.get("prompt_id")
            state = "uncertain" if prompt_id else "failed"
            error = str(getattr(result, "error", None) or "ComfyUI no completó el trabajo")[:2000]
            with studio.LOCK:
                record = _read_record(studio.project_path(pid), record_path)
                record.update(state=state, stage="uncertain" if state == "uncertain" else "error",
                              updated_at=studio.now(), completed_at=studio.now(),
                              error=error, prompt_id=prompt_id)
                studio.save_json(record_path, record)
            return
        actual = Path(str(data.get("output") or "")).resolve()
        if actual != raw_output.resolve() or raw_output.is_symlink() or not raw_output.is_file() or raw_output.stat().st_size <= 0:
            raise ValueError("Wan no entregó el MP4 esperado dentro del proyecto")
        if dialogue_text:
            with studio.LOCK:
                record = _read_record(studio.project_path(pid), record_path)
                record.update(state="running", stage="synchronizing_lips", updated_at=studio.now())
                studio.save_json(record_path, record)
            from tools.avatar.musetalk_lip_sync import MuseTalkLipSync
            synced = MuseTalkLipSync().execute({
                "operation": "postprocess", "video_path": str(raw_output),
                "audio_path": str(padded_audio), "output_path": str(output),
                "use_float16": True, "timeout_seconds": 1800,
            })
            if not getattr(synced, "success", False):
                raise ValueError(str(getattr(synced, "error", None) or "MuseTalk no pudo sincronizar la voz"))
            sync_data = getattr(synced, "data", {}) or {}
            if (Path(str(sync_data.get("output") or "")).resolve() != output.resolve()
                    or output.is_symlink() or not output.is_file() or output.stat().st_size <= 0):
                raise ValueError("MuseTalk no entregó un MP4 final verificable con voz")
            raw_output.unlink(missing_ok=True)
        if output.is_symlink() or not output.is_file() or output.stat().st_size <= 0:
            raise ValueError("No existe un MP4 final válido")
        with studio.LOCK:
            record = _read_record(studio.project_path(pid), record_path)
            model = data.get("model", "Wan 2.2 T2V local")
            if dialogue_text:
                model += " + Piper local + MuseTalk local"
            record.update(
                state="completed", stage="completed", updated_at=studio.now(), completed_at=studio.now(),
                relative_path=f"medios_generados/{output.name}", bytes=output.stat().st_size,
                model=model, workflow_provenance=data.get("workflow_provenance"),
                audio_verified=bool(dialogue_text),
            )
            studio.save_json(record_path, record)
    except Exception as exc:
        with studio.LOCK:
            record = _read_record(studio.project_path(pid), record_path)
            prompt_id = getattr(exc, "prompt_id", None)
            record.update(state="uncertain" if prompt_id else "failed",
                          stage="uncertain" if prompt_id else "error", updated_at=studio.now(),
                          completed_at=studio.now(), error=str(exc)[:2000], prompt_id=prompt_id)
            studio.save_json(record_path, record)
    finally:
        if padded_audio:
            padded_audio.unlink(missing_ok=True)
        with studio.LOCK:
            ACTIVE.pop(key, None)
            claim = record_path.with_suffix(".claim")
            try:
                latest = _read_record(studio.project_path(pid), record_path)
                if latest.get("state") != "uncertain":
                    claim.unlink(missing_ok=True)
            except (OSError, ValueError):
                pass


def start(pid: str, data: dict, *, scene_batch: bool = False) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Se requiere un objeto JSON")
    prompt = data.get("prompt")
    if not isinstance(prompt, str):
        raise ValueError("Escribe un prompt de texto para Wan")
    prompt = prompt.strip()
    if not prompt or len(prompt) > MAX_PROMPT_CHARS or "\x00" in prompt:
        raise ValueError(f"El prompt debe tener entre 1 y {MAX_PROMPT_CHARS} caracteres")
    allowed = {"prompt", "request_id", "allow_single_short_clip", "accept_silent_output",
               "dialogue_text", "seed", "duration_seconds"}
    if set(data) - allowed:
        raise ValueError("La solicitud contiene campos desconocidos")
    validate_generation(pid, data, scene_batch=scene_batch)
    request_id = _request_id(data.get("request_id"))
    brief = get_brief(pid)
    voice_source = "\n".join((brief.get("original_request", ""), brief.get("requirements", {}).get("sound", "")))
    requested_speech = speech_requested(voice_source)
    dialogue_text = data.get("dialogue_text")
    if dialogue_text is None and requested_speech and not scene_batch:
        dialogue_text = " ".join(extract_spoken_dialogue(voice_source))
    if dialogue_text is not None and (not isinstance(dialogue_text, str) or len(dialogue_text) > 1000
                                     or "\x00" in dialogue_text):
        raise ValueError("El diálogo literal de esta escena no es válido")
    dialogue_text = (dialogue_text or "").strip()
    if dialogue_text:
        source_dialogue = " ".join(extract_spoken_dialogue(voice_source))
        if dialogue_text not in source_dialogue:
            raise ValueError("El diálogo de escena debe proceder literalmente del Audio: del encargo")
        voice_profile = speech_availability()
        if not voice_profile.get("available"):
            raise GenerationUnavailable(voice_profile.get("reason") or "Piper/MuseTalk local no disponible")
    else:
        voice_profile = None
    seed = data.get("seed")
    if seed is not None and (type(seed) is not int or not 1 <= seed <= 2**64 - 1):
        raise ValueError("La semilla debe ser un entero entre 1 y 2^64-1")
    prompt_hash = hashlib.sha256(json.dumps(
        {"prompt": prompt, "dialogue_text": dialogue_text, "seed": seed},
        ensure_ascii=False, sort_keys=True,
    ).encode("utf-8")).hexdigest()
    duration_seconds = data.get("duration_seconds", brief.get("requested_duration_seconds") or (81 / 16))
    if (isinstance(duration_seconds, bool) or not isinstance(duration_seconds, (int, float))
            or not 0.1 <= float(duration_seconds) <= 81 / 16):
        raise ValueError("La duración de voz debe estar entre 0.1 y 5.0625 segundos por escena")
    duration_seconds = float(duration_seconds)
    project, folder, record_path, claim, output = _paths(pid, request_id)
    editor.state(pid)
    with studio.LOCK:
        if record_path.exists():
            record = _read_record(project, record_path)
            if record.get("prompt_sha256") != prompt_hash:
                raise editor.Conflict("request_id ya corresponde a otros datos de generación")
            return {**status(pid, request_id), "reused_request": True}
        if not scene_batch:
            import sys
            batches = sys.modules.get("lib.studio_text_video_scenes")
            if ACTIVE or (batches and batches.ACTIVE):
                raise editor.Conflict("Ya hay una generación Wan activa; consulta su recibo antes de iniciar otra.")
        if claim.exists():
            raise editor.Conflict("Este trabajo tiene una reserva previa; consulta su estado antes de reintentar")
        if output.exists():
            raise editor.Conflict("La ruta del MP4 ya existe; no se sobrescribe")

    from tools.video.comfyui_video import ComfyUIVideo
    tool = ComfyUIVideo()
    workflow_path = _preflight(tool)

    with editor.guard(pid):
        editor.state(pid)
        with studio.LOCK:
            if record_path.exists() or claim.exists() or output.exists():
                raise editor.Conflict("La solicitud o su salida cambió durante la validación")
            import sys
            batches = sys.modules.get("lib.studio_text_video_scenes")
            if ACTIVE or (not scene_batch and batches and batches.ACTIVE):
                raise editor.Conflict("Ya hay una generación Wan activa; consulta su recibo antes de iniciar otra.")
            folder.mkdir(parents=True, exist_ok=True)
            output.parent.mkdir(parents=True, exist_ok=True)
            try:
                with claim.open("x", encoding="utf-8") as stream:
                    json.dump({"request_id": request_id, "project_id": pid}, stream)
            except FileExistsError as exc:
                raise editor.Conflict("Otra solicitud reservó este trabajo") from exc
            now = studio.now()
            record = {
                "request_id": request_id, "project_id": pid, "state": "queued",
                "profile": PROFILE, "prompt_sha256": prompt_hash, "prompt_chars": len(prompt),
                "workflow_path": workflow_path,
                "relative_path": f"medios_generados/{output.name}",
                "created_at": now, "updated_at": now,
                "scene_batch": bool(scene_batch),
                "dialogue_text": dialogue_text,
                "duration_seconds": float(duration_seconds),
                "voice_profile": voice_profile,
                "seed": seed,
            }
            studio.save_json(record_path, record)
            thread = threading.Thread(
                target=_run, args=(pid, request_id, prompt, tool, record_path, output),
                name=f"wan-t2v-{request_id[:8]}", daemon=True,
            )
            ACTIVE[(pid, request_id)] = thread
            try:
                thread.start()
            except Exception:
                ACTIVE.pop((pid, request_id), None)
                claim.unlink(missing_ok=True)
                record.update(state="failed", error="No se pudo iniciar el trabajador local", updated_at=studio.now())
                studio.save_json(record_path, record)
                raise
    return {**status(pid, request_id), "reused_request": False}
