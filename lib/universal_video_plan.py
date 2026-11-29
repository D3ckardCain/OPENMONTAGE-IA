"""Project-scoped universal video brief and storyboard contract.

This module validates and persists plans; it does not make creative decisions,
call a model, or trigger media generation.
"""
from copy import deepcopy
from jsonschema import ValidationError
from lib import production_studio as studio
from schemas.artifacts import validate_artifact

ARTIFACT = "artifacts/universal_video_plan.json"


def empty_document():
    return {"version":"1.0","input":{"original_request":"","transcript":"","options":{
        "objective":"","platform":"","language":"","target_duration_seconds":None,"own_material":""}},
        "analysis":{"status":"not_requested","model":None,"message":""},
        "plan":{"status":"draft","facts":[],"suggestions":[],"questions":[],"scenes":[]}}


def validate_document(value):
    if not isinstance(value,dict):
        raise ValueError("El plan universal debe ser un objeto JSON")
    try:
        validate_artifact("universal_video_plan",value)
    except ValidationError as exc:
        raise ValueError("Plan universal inválido: "+exc.message[:240]) from exc
    if len(value["input"]["original_request"])>12000 or len(value["input"]["transcript"])>200000:
        raise ValueError("Solicitud o transcripción supera el límite local")
    ids=[s["id"] for s in value["plan"]["scenes"]]
    if len(ids)!=len(set(ids)):
        raise ValueError("Los identificadores de escena deben ser únicos")
    if value["analysis"]["status"]=="completed" and not value["analysis"]["model"]:
        raise ValueError("No se puede declarar análisis terminado sin identificar el modelo local")
    if value["plan"]["status"]=="approved" and not value["plan"]["scenes"]:
        raise ValueError("No se puede aprobar un plan sin escenas")
    for fact in value["plan"]["facts"]:
        if fact["source_type"]=="unsupported" and not fact["needs_confirmation"]:
            raise ValueError("Un hecho sin respaldo debe quedar marcado para confirmación")
        if fact["source_type"]=="source" and not fact["source_ref"]:
            raise ValueError("Un hecho de fuente requiere referencia verificable")
    return deepcopy(value)


def read(project_id):
    project=studio.project_path(project_id)
    path=project/ARTIFACT
    if path.is_symlink():
        raise ValueError("El plan del proyecto no puede ser un enlace simbólico")
    value=studio.read_json(path,None)
    return empty_document() if value is None else validate_document(value)


def save(project_id,value):
    project=studio.project_path(project_id)
    normalized=validate_document(value)
    path=project/ARTIFACT
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.is_symlink():
        raise ValueError("El plan del proyecto no puede ser un enlace simbólico")
    studio.save_json(path,normalized)
    return {"saved":True,"project_id":project_id,"path":ARTIFACT,"document":normalized}


def model_readiness(settings=None, request=None):
    """Read only the configured Ollama model catalog on the local endpoint."""
    settings = settings or studio.settings()
    model = settings.get("model", "")
    try:
        reply = (request or studio.local_request)(settings["ollama_url"], "/api/tags", timeout=2)
    except (OSError, ValueError, KeyError) as exc:
        return {"available":False,"model":None,"reason":"Ollama local no responde: "+str(exc)[:180]+". La entrada y el storyboard manual siguen disponibles."}
    models = [item.get("name") for item in reply.get("models", []) if isinstance(item, dict) and isinstance(item.get("name"), str)]
    if model and model in models:
        return {"available":True,"model":model,"models":models,"reason":"Modelo local configurado y detectado."}
    reason = "No hay modelos locales detectados." if not models else ("No se seleccionó un modelo en Preferencias." if not model else "El modelo configurado no aparece en Ollama.")
    return {"available":False,"model":None,"models":models,"reason":reason+" La entrada y el storyboard manual siguen disponibles."}


def read_for_agent(project_id, offset=0, limit=12000):
    """Bound model context while preserving the complete transcript on disk."""
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 12000:
        raise ValueError("Paginación local inválida")
    document = read(project_id)
    transcript = document["input"]["transcript"]
    return {
        "version": document["version"],
        "input": {
            "original_request": document["input"]["original_request"],
            "options": document["input"]["options"],
            "transcript_chunk": transcript[offset:offset + limit],
            "transcript_characters": len(transcript),
            "transcript_offset": offset,
            "transcript_next_offset": min(len(transcript), offset + limit),
            "transcript_has_more": offset + limit < len(transcript),
        },
        "analysis": document["analysis"],
        "plan": document["plan"],
    }


def save_agent_plan(project_id, plan_value, analysis_value):
    """Update agent-authored fields while retaining the full user source verbatim."""
    document = read(project_id)
    document["plan"] = plan_value
    document["analysis"] = analysis_value
    return save(project_id, document)
