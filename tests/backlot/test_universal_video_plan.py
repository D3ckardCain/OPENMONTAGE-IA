"""Offline universal-plan contract tests. No model or media generation."""
import pytest
from lib import universal_video_plan as plan


def doc():
    return plan.empty_document()


@pytest.mark.parametrize("brief,method",[
 ("Partido de fútbol; el uniforme solo es pertinente si se solicita.","user_material"),
 ("Vídeo educativo para pacientes de hospital.","user_material"),
 ("Anuncio de un producto.","image"),
 ("Historia basada en transcripción.","user_material"),
])
def test_free_brief_and_transcript_are_preserved(brief,method):
    value=doc()
    value["input"]["original_request"]=brief
    value["input"]["transcript"]="Transcripción sintética exacta."
    value["plan"]["scenes"]=[{"id":"s1","purpose":"Contexto","duration_seconds":5,"visual":"",
     "narration":"","on_screen_text":"","audio":"","resources":[],"method":method,
     "source_refs":["input.original_request"],"status":"draft"}]
    assert plan.validate_document(value)["input"]==value["input"]


def test_question_and_suggestion_are_distinguished():
    value=doc()
    value["plan"]["questions"]=[{"question":"¿Cuál es el producto?","why_it_matters":"Evitar una marca incorrecta.","required":True,"safe_to_decide":False}]
    value["plan"]["suggestions"]=[{"text":"Empezar con un plano general.","origin":"agent_suggestion"}]
    checked=plan.validate_document(value)
    assert checked["plan"]["questions"][0]["required"]
    assert checked["plan"]["suggestions"][0]["origin"]=="agent_suggestion"


def test_ambiguous_request_does_not_force_universal_fields():
    value=doc();value["input"]["original_request"]="Haz algo interesante."
    assert plan.validate_document(value)["plan"]["scenes"]==[]


def test_unsupported_medical_fact_must_be_flagged():
    value=doc();value["plan"]["facts"]=[{"claim":"Dato clínico sintético","source_type":"unsupported","source_ref":"","needs_confirmation":False}]
    with pytest.raises(ValueError,match="confirmación"):plan.validate_document(value)


def test_fact_from_source_requires_reference():
    value=doc();value["plan"]["facts"]=[{"claim":"Dato","source_type":"source","source_ref":"","needs_confirmation":False}]
    with pytest.raises(ValueError,match="referencia"):plan.validate_document(value)


def test_missing_local_model_is_blocked_without_disabling_manual_mode():
    status=plan.model_readiness({"ollama_ready":False,"models":[],"settings":{"model":""}})
    assert not status["available"] and "manual" in status["reason"]
    value=doc();value["analysis"]={"status":"blocked","model":None,"message":status["reason"]}
    assert plan.validate_document(value)["analysis"]["status"]=="blocked"


def test_no_claim_of_analysis_without_model_identity():
    value=doc();value["analysis"]={"status":"completed","model":None,"message":"ok"}
    with pytest.raises(ValueError,match="identificar"):plan.validate_document(value)


def test_duplicate_scene_ids_are_rejected():
    value=doc();base={"purpose":"","duration_seconds":2,"visual":"","narration":"","on_screen_text":"","audio":"","resources":[],"method":"unknown","source_refs":[],"status":"draft"}
    value["plan"]["scenes"]=[{"id":"a",**base},{"id":"a",**base}]
    with pytest.raises(ValueError,match="únicos"):plan.validate_document(value)


def test_agent_transcript_reader_is_bounded_and_keeps_full_source(tmp_path,monkeypatch):
    from lib import production_studio as studio
    monkeypatch.setattr(studio,"PROJECTS_DIR",tmp_path)
    project=tmp_path/"qa-plan"
    project.mkdir()
    (project/"production_request.json").write_text("{}",encoding="utf-8")
    document=doc()
    document["input"]["transcript"]="A"*25000
    plan.save("qa-plan",document)
    result=plan.read_for_agent("qa-plan",offset=12000,limit=12000)
    assert len(result["input"]["transcript_chunk"])==12000
    assert result["input"]["transcript_has_more"] is True
    assert result["input"]["transcript_characters"]==25000
    assert len(plan.read("qa-plan")["input"]["transcript"])==25000


def test_agent_save_preserves_entire_original_request_and_transcript(tmp_path,monkeypatch):
    from lib import production_studio as studio
    monkeypatch.setattr(studio,"PROJECTS_DIR",tmp_path)
    project=tmp_path/"qa-plan-preserve"
    project.mkdir()
    (project/"production_request.json").write_text("{}",encoding="utf-8")
    document=doc()
    document["input"]["original_request"]="Fuente íntegra del usuario."
    document["input"]["transcript"]="Transcripción completa: "+"x"*25000
    plan.save("qa-plan-preserve",document)
    proposal=doc()["plan"]
    proposal["scenes"]=[{"id":"scene-1","purpose":"Contexto","duration_seconds":3,
      "visual":"Propuesta, no hecho observado","narration":"","on_screen_text":"",
      "audio":"","resources":[],"method":"user_material","source_refs":["input.transcript"],
      "status":"draft"}]
    result=plan.save_agent_plan("qa-plan-preserve",proposal,
      {"status":"completed","model":"fixture-local-model","message":"Fixture sintético; sin inferencia"})
    saved=plan.read("qa-plan-preserve")
    assert saved["input"]==document["input"]
    assert saved["plan"]==proposal
    assert result["document"]["analysis"]["model"]=="fixture-local-model"



def _scene(identifier, purpose):
    return {"id":identifier,"purpose":purpose,"duration_seconds":4,"visual":"Descripción sintética",
        "narration":"","on_screen_text":"","audio":"","resources":[],"method":"user_material",
        "source_refs":["input.original_request"],"status":"draft"}


def _studio_client(tmp_path, monkeypatch, project_id="qa-plan-api"):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backlot.studio_routes import create_studio_router
    from lib import production_studio as studio
    project = tmp_path / project_id
    project.mkdir()
    (project / "production_request.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(studio, "PROJECTS_DIR", tmp_path)
    app = FastAPI()
    app.include_router(create_studio_router())
    return TestClient(app), project_id


def test_studio_api_reopens_edited_approved_storyboard_without_starting_render(tmp_path, monkeypatch):
    from unittest.mock import Mock
    from lib import production_agent as agent

    client, project_id = _studio_client(tmp_path, monkeypatch)
    start = Mock(side_effect=AssertionError("Plan approval must not start an agent or render"))
    monkeypatch.setattr(agent, "start", start)

    source = doc()
    source["input"]["original_request"] = "Crear una historia desde una descripción libre."
    source["input"]["transcript"] = "Texto fuente sintético completo."
    source["plan"]["scenes"] = [_scene("scene-a", "Apertura"), _scene("scene-b", "Cierre")]
    response = client.put(f"/api/studio/projects/{project_id}/video-plan", json=source)
    assert response.status_code == 200, response.text

    edited = response.json()["document"]
    edited["plan"]["scenes"].reverse()
    edited["plan"]["scenes"][0]["purpose"] = "Cierre revisado por el usuario"
    edited["plan"]["status"] = "approved"
    response = client.put(f"/api/studio/projects/{project_id}/video-plan", json=edited)
    assert response.status_code == 200, response.text

    reopened = client.get(f"/api/studio/projects/{project_id}/video-plan")
    assert reopened.status_code == 200, reopened.text
    saved = reopened.json()
    assert saved["input"] == source["input"]
    assert [scene["id"] for scene in saved["plan"]["scenes"]] == ["scene-b", "scene-a"]
    assert saved["plan"]["scenes"][0]["purpose"] == "Cierre revisado por el usuario"
    assert saved["plan"]["status"] == "approved"
    start.assert_not_called()


def test_studio_plan_analysis_without_local_model_blocks_and_preserves_manual_input(tmp_path, monkeypatch):
    from unittest.mock import Mock
    from lib import production_agent as agent

    client, project_id = _studio_client(tmp_path, monkeypatch, "qa-plan-no-model")
    source = doc()
    source["input"]["original_request"] = "Video educativo sintético sin campos obligatorios."
    source["input"]["transcript"] = "Transcripción fuente intacta."
    response = client.put(f"/api/studio/projects/{project_id}/video-plan", json=source)
    assert response.status_code == 200, response.text

    monkeypatch.setattr(plan, "model_readiness", lambda: {
        "available": False, "model": None,
        "reason": "Ollama local no responde; el modo manual sigue disponible."
    })
    start = Mock(side_effect=AssertionError("Unavailable local model must not start work"))
    monkeypatch.setattr(agent, "start", start)

    blocked = client.post(f"/api/studio/projects/{project_id}/video-plan/analyze", json={})
    assert blocked.status_code == 409
    assert "modo manual" in blocked.text
    saved = client.get(f"/api/studio/projects/{project_id}/video-plan").json()
    assert saved["input"] == source["input"]
    assert saved["analysis"]["status"] == "not_requested"
    assert saved["plan"]["status"] == "draft"
    start.assert_not_called()


def test_clarifications_are_explicitly_unresolved_or_safe_to_decide():
    value = doc()
    value["plan"]["questions"] = [
        {"question":"¿Qué producto debe aparecer?","why_it_matters":"Evita atribuir una marca no indicada.","required":True,"safe_to_decide":False},
        {"question":"¿Prefieres música o ambiente?","why_it_matters":"Es una preferencia creativa opcional.","required":False,"safe_to_decide":True},
    ]
    questions = plan.validate_document(value)["plan"]["questions"]
    assert questions[0]["required"] and not questions[0]["safe_to_decide"]
    assert not questions[1]["required"] and questions[1]["safe_to_decide"]
