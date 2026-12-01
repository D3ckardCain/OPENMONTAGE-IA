from __future__ import annotations

import json
import time
import urllib.error
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backlot.server import create_app
from lib import production_studio as studio, studio_editor as editor
from lib import studio_text_to_video as jobs, studio_text_video_storyboard as storyboard
from lib.wan_presets import config as wan_config


class FakeClient:
    available = True
    missing = []

    def is_available(self):
        return self.available

    def unavailable_reason(self):
        return "ComfyUI simulado fuera de línea"

    def check_models(self, names):
        self.checked = tuple(names)
        return [], list(self.missing)


class FakeComfyUIVideo:
    mode = "complete"
    calls = 0
    last_inputs = None

    def __init__(self):
        self._client = FakeClient()

    def execute(self, inputs):
        type(self).calls += 1
        type(self).last_inputs = inputs
        if self.mode == "complete":
            output = __import__("pathlib").Path(inputs["output_path"])
            output.write_bytes(b"simulated mp4 bytes")
            return SimpleNamespace(success=True, data={"output": str(output), "model": "fake-wan"}, error=None)
        if self.mode == "uncertain":
            return SimpleNamespace(success=False, data={"prompt_id": "comfy-prompt-123"}, error="poll timeout")
        return SimpleNamespace(success=False, data={}, error="node validation error")


@pytest.fixture
def text_video(monkeypatch, tmp_path):
    monkeypatch.setattr(studio, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(jobs, "ACTIVE", {})
    FakeComfyUIVideo.calls = 0
    FakeComfyUIVideo.last_inputs = None
    FakeComfyUIVideo.mode = "complete"
    fake = FakeClient()
    monkeypatch.setattr(FakeComfyUIVideo, "__init__", lambda self: setattr(self, "_client", fake))
    monkeypatch.setattr("tools.video.comfyui_video.ComfyUIVideo", FakeComfyUIVideo)
    expected = wan_config(jobs.PROFILE)
    monkeypatch.setattr("lib.model_adapters.configuration", lambda family: {**expected, "preset": jobs.PROFILE})
    pid = editor.create("T2V de prueba")['project_id']
    # Studio only trusts loopback Host values; TestClient defaults to testserver.
    return TestClient(create_app(), base_url="http://127.0.0.1"), pid, fake


def post(client, pid, request_id="a" * 32, prompt="Nubes moviéndose lentamente", **options):
    return client.post(f"/api/studio/editor/{pid}/text-to-video", json={"prompt": prompt, "request_id": request_id, **options})


def wait_for(client, pid, request_id, expected):
    for _ in range(100):
        response = client.get(f"/api/studio/editor/{pid}/text-to-video/requests/{request_id}")
        if response.status_code == 200 and response.json()["state"] == expected:
            return response.json()
        time.sleep(0.01)
    pytest.fail(f"El trabajo no llegó a {expected}: {response.text}")


def test_local_flow_saves_mp4_in_active_project(text_video):
    client, pid, fake = text_video
    response = post(client, pid)
    assert response.status_code == 202
    assert tuple(fake.checked)
    completed = wait_for(client, pid, "a" * 32, "completed")
    assert completed["profile"] == jobs.PROFILE
    assert "relative_path" not in completed
    assert FakeComfyUIVideo.last_inputs["operation"] == "text_to_video"
    assert FakeComfyUIVideo.last_inputs["model_family"] == "wan2.2"
    assert FakeComfyUIVideo.last_inputs["wan_workflow_path"] == wan_config(jobs.PROFILE)["workflow_path"]
    assert completed["bytes"] == len(b"simulated mp4 bytes")
    assert completed["video_url"].endswith("/video")
    output = studio.project_path(pid) / "medios_generados" / f"wan-t2v-{'a' * 32}.mp4"
    assert output.read_bytes() == b"simulated mp4 bytes"
    downloaded = client.get(completed["video_url"])
    assert downloaded.status_code == 200
    assert downloaded.content == b"simulated mp4 bytes"
    assert downloaded.headers["content-type"].startswith("video/mp4")


def test_completed_receipt_is_listed_after_reopening_project(text_video):
    client, pid, _ = text_video
    assert post(client, pid).status_code == 202
    completed = wait_for(client, pid, "a" * 32, "completed")

    # Re-open the editable project as Studio does on project selection/reload.
    reopened = client.get(f"/api/studio/editor/{pid}")
    assert reopened.status_code == 200
    assert reopened.json()["revision"] == 0

    results = client.get(f"/api/studio/editor/{pid}/text-to-video/results")
    assert results.status_code == 200
    assert len(results.json()) == 1
    media = results.json()[0]
    assert media["request_id"] == "a" * 32
    assert media["video_url"] == completed["video_url"]
    assert media["bytes"] == len(b"simulated mp4 bytes")
    assert "relative_path" not in media
    assert str(studio.project_path(pid)) not in media.values()


def test_read_only_availability_requires_wan_preflight_without_submission(text_video):
    client, pid, fake = text_video
    ready = client.get(f"/api/studio/editor/{pid}/text-to-video/availability")
    assert ready.status_code == 200
    assert ready.json() == {
        "available": True,
        "profile": jobs.PROFILE,
        "workflow": "wan22-t2v-4step.json",
        "required_models": 6,
    }
    assert tuple(fake.checked)
    assert FakeComfyUIVideo.calls == 0

    fake.available = False
    unavailable = client.get(f"/api/studio/editor/{pid}/text-to-video/availability")
    assert unavailable.status_code == 200
    assert unavailable.json()["available"] is False
    assert "fuera de línea" in unavailable.json()["reason"]
    assert FakeComfyUIVideo.calls == 0


def test_read_only_availability_reports_missing_wan_weights(text_video):
    client, pid, fake = text_video
    fake.missing = ["wan2.2_t2v_low_noise_14B_fp8_scaled.safetensors"]
    response = client.get(f"/api/studio/editor/{pid}/text-to-video/availability")
    assert response.status_code == 200
    assert response.json()["available"] is False
    assert fake.missing[0] in response.json()["reason"]
    assert FakeComfyUIVideo.calls == 0


def test_completed_result_adds_to_timeline_without_browser_path(text_video, monkeypatch):
    client, pid, _ = text_video
    assert post(client, pid).status_code == 202
    wait_for(client, pid, "a" * 32, "completed")
    monkeypatch.setattr(editor, "probe", lambda path: {
        "duration": 1.0, "kind": "video", "audio": False, "width": 16, "height": 9,
    })
    monkeypatch.setattr(editor, "digest", lambda path: "a" * 64)

    rejected = client.post(
        f"/api/studio/editor/{pid}/text-to-video/requests/{'a' * 32}/add",
        json={"revision": 0, "relative_path": "medios_generados/otro.mp4"},
    )
    assert rejected.status_code == 400

    added = client.post(
        f"/api/studio/editor/{pid}/text-to-video/requests/{'a' * 32}/add",
        json={"revision": 0},
    )
    assert added.status_code == 200
    result = added.json()
    assert result["edit"]["edit_decisions"]["cuts"][0]["source"] == (
        f"medios_generados/wan-t2v-{'a' * 32}.mp4"
    )
    assert result["edit"]["events"][-1]["operation"] == "add_generated_video"
    assert result["edit"]["undo"]
    assert editor.source(pid, result["source_id"]).name == f"wan-t2v-{'a' * 32}.mp4"
    reopened = client.get(f"/api/studio/editor/{pid}")
    assert reopened.status_code == 200
    media = client.get(f"/api/studio/editor/{pid}/source/{result['source_id']}")
    assert media.status_code == 200
    assert media.content == b"simulated mp4 bytes"
    assert client.get(f"/api/studio/editor/{pid}/text-to-video/results").json() == []


@pytest.mark.parametrize("prompt", ["", "  ", "x" * (jobs.MAX_PROMPT_CHARS + 1)])
def test_prompt_is_validated_before_comfyui(text_video, prompt):
    client, pid, _ = text_video
    response = post(client, pid, prompt=prompt)
    assert response.status_code == 400
    assert FakeComfyUIVideo.calls == 0


def test_second_wan_job_is_rejected_while_another_receipt_is_active(text_video, monkeypatch):
    client, pid, _ = text_video
    monkeypatch.setitem(jobs.ACTIVE, (pid, "f" * 32), object())
    response = post(client, pid, request_id="9" * 32)
    assert response.status_code == 409
    assert "generación Wan activa" in response.json()["detail"]
    assert FakeComfyUIVideo.calls == 0


def test_service_unavailable_is_reported_without_job(text_video):
    client, pid, fake = text_video
    fake.available = False
    response = post(client, pid)
    assert response.status_code == 503
    assert "fuera de línea" in response.json()["detail"]
    assert FakeComfyUIVideo.calls == 0
    assert not (studio.project_path(pid) / "artifacts" / "text_to_video" / ("a" * 32 + ".json")).exists()


def test_missing_wan_models_are_reported_without_submission(text_video):
    client, pid, fake = text_video
    fake.missing = ["wan2.2_t2v_low_noise_14B_fp8_scaled.safetensors"]
    response = post(client, pid)
    assert response.status_code == 503
    assert fake.missing[0] in response.json()["detail"]
    assert FakeComfyUIVideo.calls == 0


def test_nonmatching_profile_workflow_is_not_sent(text_video, monkeypatch):
    client, pid, _ = text_video
    monkeypatch.setattr("lib.model_adapters.configuration", lambda family: {
        **wan_config(jobs.PROFILE), "preset": jobs.PROFILE,
        "workflow_path": str(studio.REPO_ROOT / "another-workflow.json"),
    })
    response = post(client, pid)
    assert response.status_code == 503
    assert "no coincide" in response.json()["detail"]
    assert FakeComfyUIVideo.calls == 0


def test_uncertain_comfyui_result_is_recoverable_without_resubmit(text_video):
    client, pid, _ = text_video
    FakeComfyUIVideo.mode = "uncertain"
    first = post(client, pid)
    assert first.status_code == 202
    uncertain = wait_for(client, pid, "a" * 32, "uncertain")
    assert uncertain["prompt_id"] == "comfy-prompt-123"
    retry = post(client, pid)
    assert retry.status_code == 202
    assert retry.json()["reused_request"] is True
    assert retry.json()["state"] == "uncertain"
    assert FakeComfyUIVideo.calls == 1


def test_tool_failure_and_unknown_request_have_clear_states(text_video):
    client, pid, _ = text_video
    FakeComfyUIVideo.mode = "failed"
    response = post(client, pid)
    assert response.status_code == 202
    failed = wait_for(client, pid, "a" * 32, "failed")
    assert "validation error" in failed["error"]
    missing = client.get(f"/api/studio/editor/{pid}/text-to-video/requests/{'b' * 32}")
    assert missing.status_code == 404


def test_receipt_exposes_only_valid_authoritative_progress():
    now = "2026-11-29T12:00:00+00:00"
    value = jobs._public({
        "request_id": "a" * 32, "project_id": "project", "state": "running",
        "stage": "generating", "created_at": now, "started_at": now,
        "progress": {"value": 25, "max": 100},
    })
    assert value["stage"] == "generating"
    assert value["elapsed_seconds"] >= 0
    assert value["progress"] == {"value": 25, "max": 100, "percent": 25.0}

    invalid = jobs._public({
        "request_id": "b" * 32, "project_id": "project", "state": "running",
        "created_at": now, "progress": {"value": 5, "max": 0},
    })
    assert invalid["stage"] == "generating"
    assert "progress" not in invalid


def test_comfy_progress_events_persist_to_same_project_receipt(text_video, monkeypatch):
    _, pid, _ = text_video
    request_id = "a" * 32
    receipt_path = studio.project_path(pid) / "artifacts" / "text_to_video" / (request_id + ".json")
    receipt_path.parent.mkdir(parents=True)
    studio.save_json(receipt_path, {"request_id": request_id, "project_id": pid, "state": "queued"})
    jobs.ACTIVE[(pid, request_id)] = object()
    for event in (
        {"event": "queued", "position": 2, "prompt_id": "comfy-123"},
        {"event": "executing", "prompt_id": "comfy-123"},
        {"value": 4, "max": 20, "prompt_id": "comfy-123"},
        {"event": "execution_complete", "prompt_id": "comfy-123"},
    ):
        jobs._record_comfy_event(pid, request_id, receipt_path, event)
    saved = studio.read_json(receipt_path)
    assert saved["stage"] == "saving"
    assert saved["prompt_id"] == "comfy-123"
    assert saved["progress"] == {"value": 4, "max": 20}



def test_long_brief_saves_without_blank_scenes_or_short_clip_consent(text_video):
    client, pid, _ = text_video
    original = "Video de 60 segundos sobre una atención hospitalaria."
    saved = client.put(f"/api/studio/editor/{pid}/text-to-video/brief", json={
        "original_request": original, "requested_duration_seconds": 60,
        "requirements": {"place": "Hospital", "sound": "Ambiente suave"},
        "acknowledgements": {},
    })
    assert saved.status_code == 200
    brief = saved.json()
    assert brief["original_request"] == original
    assert brief["technical_plan"]["segments"] == []
    assert brief["technical_plan"]["status"] == "local_model_required"
    assert brief["technical_plan"]["scene_generation_available"] is False
    assert brief["technical_plan"]["assembly_available"] is False
    assert brief["comfyui_preflight_performed"] is False
    assert brief["required_models_checked"] is False
    reopened = client.get(f"/api/studio/editor/{pid}/text-to-video/brief")
    assert reopened.status_code == 200 and reopened.json() == brief
    assert FakeComfyUIVideo.calls == 0
    assert not (studio.project_path(pid) / "artifacts" / "text_to_video" / ("a" * 32 + ".json")).exists()


def _storyboard_response(*, clarification=None, quote="atención hospitalaria"):
    role_cycle = ["context", "detail", "action", "reaction", "transition", "closing"]
    result = {
        "duration_seconds": 60,
        "scenes": [{
            "duration_seconds": 5,
            "shot_role": role_cycle[index % len(role_cycle)],
            "description": f"Plano cinematográfico que muestra {quote} de forma clara y natural.",
            "dialogue_text": "",
        } for index in range(12)],
    }
    if clarification:
        # Simula una respuesta vieja del modelo: ambos campos se ignoran.
        result["requirements"] = {"moment": "a primera hora"}
        result["scenes"][0]["clarification"] = clarification
    return result


def _mock_local_storyboard(monkeypatch, *, clarification=None, quote="atención hospitalaria"):
    monkeypatch.setattr(studio, "settings", lambda: {
        "model": "qwen-local:latest", "ollama_url": "http://127.0.0.1:11434",
    })
    response_data = _storyboard_response(clarification=clarification, quote=quote)
    calls = []
    def local_request(base, path, data=None, timeout=4, **kwargs):
        calls.append((path, data))
        if path == "/api/tags":
            return {"models": [{"name": "qwen-local:latest"}]}
        assert path == "/api/chat"
        assert data["model"] == "qwen-local:latest"
        return {"message": {"content": json.dumps(response_data, ensure_ascii=False)}}
    monkeypatch.setattr(studio, "local_request", local_request)
    return calls



def _editable_scenes(plan):
    keys = ("duration_seconds", "description", "question", "answer", "question_required",
            "shot_role", "source_quotes", "question_reason")
    return [{key: scene[key] for key in keys if key in scene} for scene in plan["segments"]]


def test_local_model_proposes_editable_grounded_60_second_storyboard(text_video, monkeypatch):
    client, pid, _ = text_video
    original = "Video de 60 segundos sobre una atención hospitalaria."
    calls = _mock_local_storyboard(monkeypatch)
    availability = client.get("/api/studio/editor/text-to-video/storyboard/availability")
    assert availability.status_code == 200 and availability.json()["available"] is True
    response = client.post("/api/studio/editor/text-to-video/storyboard", json={
        "original_request": original, "requested_duration_seconds": 60,
    })
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["source_prompt_preserved"] is True
    assert plan["source_prompt_sha256"]
    assert plan["method"] == "ollama_local_json_schema"
    assert plan["model"] == "qwen-local:latest"
    assert len(plan["segments"]) == 12
    assert round(sum(scene["duration_seconds"] for scene in plan["segments"]), 6) == 60
    assert max(scene["duration_seconds"] for scene in plan["segments"]) <= 5.0625
    assert all("atención hospitalaria" in scene["description"] for scene in plan["segments"])
    assert [path for path, _ in calls] == ["/api/tags", "/api/tags", "/api/chat"]

    saved = client.put(f"/api/studio/editor/{pid}/text-to-video/brief", json={
        "original_request": original, "requested_duration_seconds": 60,
        "requirements": {"place": "atención hospitalaria"}, "acknowledgements": {},
        "storyboard": {key: plan[key] for key in ("method", "model", "source_prompt_sha256", "generated_at", "status")},
        "scenes": _editable_scenes(plan),
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["original_request"] == original
    assert saved.json()["technical_plan"]["scene_generation_available"] is True
    assert saved.json()["technical_plan"]["assembly_available"] is True
    assert FakeComfyUIVideo.calls == 0



def test_local_storyboard_can_feed_internal_serial_batch_and_assembly(text_video, monkeypatch):
    import time
    from lib import studio_text_video_scenes as batches

    client, pid, _ = text_video
    original = "Video de 60 segundos sobre una atención hospitalaria."
    _mock_local_storyboard(monkeypatch)
    proposed = client.post("/api/studio/editor/text-to-video/storyboard", json={
        "original_request": original, "requested_duration_seconds": 60, "requirements": {},
    })
    assert proposed.status_code == 200, proposed.text
    plan = proposed.json()
    saved = client.put(f"/api/studio/editor/{pid}/text-to-video/brief", json={
        "original_request": original, "requested_duration_seconds": 60,
        "storyboard": {key: plan[key] for key in ("method", "model", "source_prompt_sha256", "generated_at", "status")},
        "scenes": _editable_scenes(plan),
    })
    assert saved.status_code == 200, saved.text

    monkeypatch.setattr(batches, "ACTIVE", {})
    monkeypatch.setattr(batches.clips, "availability", lambda project_id: {"available": True})
    started = []
    monkeypatch.setattr(batches.clips, "start", lambda project_id, data, *, scene_batch=False:
                        (started.append((project_id, data, scene_batch)) or {"request_id": data["request_id"], "state": "queued"}))
    monkeypatch.setattr(batches.clips, "status", lambda project_id, request_id: {
        "request_id": request_id, "state": "completed",
        "video_url": f"/api/studio/editor/{project_id}/text-to-video/requests/{request_id}/video",
    })
    monkeypatch.setattr(batches.time, "sleep", lambda _: None)
    assembled = []
    monkeypatch.setattr(batches.editor, "register_generated_batch_and_add",
                        lambda project_id, items, revision, batch_id:
                        (assembled.append((project_id, items, revision, batch_id)) or {"revision": 1}))

    batch_id = "7" * 32
    started_response = client.post(f"/api/studio/editor/{pid}/text-to-video/scene-batches", json={
        "request_id": batch_id, "scenes": _editable_scenes(plan), "expected_revision": 0,
        "accept_silent_output": False,
    })
    assert started_response.status_code == 202, started_response.text
    for _ in range(100):
        receipt = client.get(f"/api/studio/editor/{pid}/text-to-video/scene-batches/{batch_id}")
        if receipt.status_code == 200 and receipt.json()["state"] in ("completed", "failed", "uncertain"):
            break
        time.sleep(.01)
    assert receipt.json()["state"] == "completed"
    assert len(started) == 12 and all(item[2] is True for item in started)
    assert all(original not in item[1]["prompt"] for item in started)
    assert all("sin texto" in item[1]["prompt"] for item in started)
    assert len(assembled) == 1 and len(assembled[0][1]) == 12
    assert sum(item["duration_seconds"] for item in assembled[0][1]) == 60
    assert FakeComfyUIVideo.calls == 0

def test_local_storyboard_ignores_legacy_clarifications_and_never_blocks(text_video, monkeypatch):
    client, pid, _ = text_video
    original = "Video de 60 segundos sobre una atención hospitalaria."
    clarification = {"question": "¿Qué aspecto de la atención debe destacarse?",
                    "reason": "La petición no identifica el foco y esto cambia las escenas.",
                    "required": True}
    _mock_local_storyboard(monkeypatch, clarification=clarification)
    response = client.post("/api/studio/editor/text-to-video/storyboard", json={
        "original_request": original, "requested_duration_seconds": 60, "requirements": {},
    })
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["segments"][0]["question"] == ""
    assert plan["segments"][0]["question_reason"] == ""
    assert plan["segments"][0]["question_required"] is False
    saved = client.put(f"/api/studio/editor/{pid}/text-to-video/brief", json={
        "original_request": original, "requested_duration_seconds": 60,
        "storyboard": {key: plan[key] for key in ("method", "model", "source_prompt_sha256", "generated_at", "status")},
        "scenes": _editable_scenes(plan),
    })
    assert saved.status_code == 200
    assert saved.json()["technical_plan"]["status"] == "ready_for_scene_batch"
    assert saved.json()["technical_plan"]["scene_generation_available"] is True
    assert FakeComfyUIVideo.calls == 0



def test_local_storyboard_does_not_block_on_legacy_requirement_fields(text_video, monkeypatch):
    client, _, _ = text_video
    _mock_local_storyboard(monkeypatch)
    response = client.post("/api/studio/editor/text-to-video/storyboard", json={
        "original_request": "Video educativo de 60 segundos sobre una visita al hospital.",
        "requested_duration_seconds": 60,
        "requirements": {"moment": "por la mañana", "sound": "música suave"},
    })
    assert response.status_code == 200, response.text
    plan = response.json()
    assert len(plan["segments"]) == 12
    assert all(not scene["question"] and scene["question_required"] is False for scene in plan["segments"])
    assert FakeComfyUIVideo.calls == 0


def test_storyboard_analysis_requires_user_chosen_total_duration(text_video, monkeypatch):
    client, _, _ = text_video
    _mock_local_storyboard(monkeypatch)
    response = client.post("/api/studio/editor/text-to-video/storyboard", json={
        "original_request": "Video educativo sobre atención hospitalaria.",
        "requested_duration_seconds": None, "requirements": {},
    })
    assert response.status_code == 400
    assert "Elige la duración total" in response.json()["detail"]
    assert FakeComfyUIVideo.calls == 0

def test_missing_local_model_blocks_analysis_without_creating_blank_plan(text_video, monkeypatch):
    client, pid, _ = text_video
    monkeypatch.setattr(studio, "settings", lambda: {
        "model": "", "ollama_url": "http://127.0.0.1:11434",
    })
    called = []
    def local_request(base, path, data=None, timeout=4, **kwargs):
        called.append((base, path))
        return {"models": []}
    monkeypatch.setattr(studio, "local_request", local_request)
    availability = client.get("/api/studio/editor/text-to-video/storyboard/availability")
    assert availability.status_code == 200
    assert availability.json()["available"] is False
    assert availability.json()["requirements"]
    blocked = client.post("/api/studio/editor/text-to-video/storyboard", json={
        "original_request": "Video sintético de 60 segundos.", "requested_duration_seconds": 60,
        "requirements": {},
    })
    assert blocked.status_code == 503
    assert "Storyboard local no disponible" in blocked.json()["detail"]
    saved = client.put(f"/api/studio/editor/{pid}/text-to-video/brief", json={
        "original_request": "Video sintético de 60 segundos.", "requested_duration_seconds": 60,
    })
    assert saved.status_code == 200
    assert saved.json()["technical_plan"]["segments"] == []
    assert saved.json()["technical_plan"]["status"] == "local_model_required"
    assert called == [
        ("http://127.0.0.1:11434", "/api/tags"),
        ("http://127.0.0.1:11434", "/api/tags"),
    ]
    assert FakeComfyUIVideo.calls == 0


def test_storyboard_autodetects_exact_installed_gemma4_tag_without_changing_agent_model(text_video, monkeypatch):
    client, _, _ = text_video
    settings = {"model": "openmontage-qwen3-8b:q4_k_m-local", "ollama_url": "http://127.0.0.1:11434"}
    monkeypatch.setattr(studio, "settings", lambda: dict(settings))
    calls = []

    def local_request(base, path, data=None, timeout=4, **kwargs):
        calls.append((path, data))
        if path == "/api/tags":
            return {"models": [{"name": "gemma4:latest"}]}
        assert path == "/api/chat"
        assert data["model"] == "gemma4:latest"
        return {"message": {"content": json.dumps(_storyboard_response(), ensure_ascii=False)}}

    monkeypatch.setattr(studio, "local_request", local_request)
    availability = client.get("/api/studio/editor/text-to-video/storyboard/availability")
    assert availability.status_code == 200
    assert availability.json()["available"] is True
    assert availability.json()["model"] == "gemma4:latest"
    assert availability.json()["selection"] == "auto_detected"

    response = client.post("/api/studio/editor/text-to-video/storyboard", json={
        "original_request": "Video educativo sobre atención hospitalaria.",
        "requested_duration_seconds": 60,
        "requirements": {},
    })
    assert response.status_code == 200, response.text
    assert response.json()["model"] == "gemma4:latest"
    assert response.json()["source_prompt_preserved"] is True
    assert [path for path, _ in calls] == ["/api/tags", "/api/tags", "/api/chat"]
    assert settings["model"] == "openmontage-qwen3-8b:q4_k_m-local"
    assert FakeComfyUIVideo.calls == 0


def test_long_duration_never_falls_back_to_short_and_sound_never_needs_acknowledgement(text_video, monkeypatch):
    client, pid, _ = text_video
    saved = client.put(f"/api/studio/editor/{pid}/text-to-video/brief", json={
        "original_request": "A 60 second video with spoken dialogue", "requested_duration_seconds": 60,
        "requirements": {"sound": "Música suave"},
    })
    assert saved.status_code == 200
    monkeypatch.setattr(jobs, "_preflight", lambda tool: (_ for _ in ()).throw(AssertionError("preflight must not run")))
    response = post(client, pid, allow_single_short_clip=True, accept_silent_output=False)
    assert response.status_code == 400 and "plan completo de escenas" in response.json()["detail"]
    assert FakeComfyUIVideo.calls == 0


def test_explicit_scene_batch_generates_serially_and_assembles_once(text_video, monkeypatch):
    import time
    from lib import studio_text_video_scenes as batches

    client, pid, _ = text_video
    original = "Video educativo sintético de 10 segundos, conservar este encargo."
    scenes = [
        {"duration_seconds": 5, "description": "Toma inicial de una sala vacía iluminada suavemente."},
        {"duration_seconds": 5, "description": "Toma final de la misma sala con un gráfico geométrico."},
    ]
    saved = client.put(f"/api/studio/editor/{pid}/text-to-video/brief", json={
        "original_request": original, "requested_duration_seconds": 10,
        "requirements": {}, "acknowledgements": {}, "scenes": scenes,
    })
    assert saved.status_code == 200
    assert saved.json()["original_request"] == original
    assert saved.json()["technical_plan"]["scene_generation_available"] is True
    assert saved.json()["technical_plan"]["assembly_available"] is True

    # The short-clip acknowledgement still cannot authorize a long request.
    blocked = post(client, pid, request_id="c" * 32, allow_single_short_clip=False)
    assert blocked.status_code == 400 and "plan completo de escenas" in blocked.json()["detail"]

    starts = []
    assembled = []
    availability_calls = []
    monkeypatch.setattr(batches, "ACTIVE", {})
    def available(project_id):
        availability_calls.append(project_id)
        return {"available": True}
    monkeypatch.setattr(batches.clips, "availability", available)
    def fake_start(project_id, data, *, scene_batch=False):
        starts.append((project_id, data, scene_batch))
        return {"request_id": data["request_id"], "state": "queued"}
    monkeypatch.setattr(batches.clips, "start", fake_start)
    monkeypatch.setattr(batches.clips, "status", lambda project_id, rid: {
        "request_id": rid, "state": "completed",
        "video_url": f"/api/studio/editor/{project_id}/text-to-video/requests/{rid}/video",
    })
    def fake_assemble(project_id, items, expected, batch_id):
        assembled.append((project_id, items, expected, batch_id))
        return {"revision": 1, "edit_decisions": {"cuts": []}, "clip_ids": ["a", "b"], "source_ids": ["c", "d"]}
    monkeypatch.setattr(batches.editor, "register_generated_batch_and_add", fake_assemble)

    batch_id = "d" * 32
    response = client.post(f"/api/studio/editor/{pid}/text-to-video/scene-batches", json={
        "request_id": batch_id, "scenes": scenes, "expected_revision": 0,
        "accept_silent_output": False,
    })
    assert response.status_code == 202
    for _ in range(100):
        result = client.get(f"/api/studio/editor/{pid}/text-to-video/scene-batches/{batch_id}")
        if result.status_code == 200 and result.json()["state"] in ("completed", "failed", "uncertain"):
            break
        time.sleep(.01)
    assert result.json()["state"] == "completed"
    assert result.json()["timeline"]["edit"]["revision"] == 1
    assert [item[2] for item in starts] == [True, True]
    assert all(item[1]["allow_single_short_clip"] is False for item in starts)
    assert all(original not in item[1]["prompt"] for item in starts)
    assert all("sin texto" in item[1]["prompt"] for item in starts)
    assert scenes[0]["description"] in starts[0][1]["prompt"]
    assert scenes[1]["description"] in starts[1][1]["prompt"]
    assert len(assembled) == 1 and assembled[0][2:] == (0, batch_id)
    assert [item["duration_seconds"] for item in assembled[0][1]] == [5, 5]

    # An uncertain client retry with the same id reads the receipt and does not restart scenes.
    duplicate = client.post(f"/api/studio/editor/{pid}/text-to-video/scene-batches", json={
        "request_id": batch_id, "scenes": scenes, "expected_revision": 0,
        "accept_silent_output": False,
    })
    assert duplicate.status_code == 202 and duplicate.json()["reused_request"] is True
    listed = client.get(f"/api/studio/editor/{pid}/text-to-video/scene-batches")
    assert listed.status_code == 200 and listed.json()[0]["request_id"] == batch_id
    assert listed.json()[0]["state"] == "completed"
    assert len(starts) == 2 and len(assembled) == 1
    assert availability_calls == [pid]


def test_scene_plan_requires_explicit_prompts_and_resolved_questions(text_video):
    client, pid, _ = text_video
    scenes = [
        {"duration_seconds": 5, "description": "Toma A"},
        {"duration_seconds": 5, "description": "Toma B", "question": "¿Qué texto debe verse?"},
    ]
    response = client.put(f"/api/studio/editor/{pid}/text-to-video/brief", json={
        "original_request": "Petición original", "requested_duration_seconds": 10, "scenes": scenes,
    })
    assert response.status_code == 200
    assert response.json()["technical_plan"]["scene_generation_available"] is False
    assert response.json()["technical_plan"]["segments"][1]["status"] == "requires_clarification"
    blocked = client.post(f"/api/studio/editor/{pid}/text-to-video/scene-batches", json={
        "request_id": "e" * 32, "scenes": scenes, "expected_revision": 0, "accept_silent_output": False,
    })
    assert blocked.status_code == 400
    assert "responde la pregunta pendiente" in blocked.json()["detail"]
    assert FakeComfyUIVideo.calls == 0


def test_storyboard_retries_json_mode_after_ollama_schema_500(text_video, monkeypatch):
    client, _, _ = text_video
    response_data = _storyboard_response()
    response_data["scenes"][2]["duration_seconds"] = 25
    calls = []

    def local_request(base, path, data=None, timeout=4, **kwargs):
        if path == "/api/tags":
            return {"models": [{"name": "qwen-local:latest"}]}
        calls.append(data)
        if isinstance(data["format"], dict):
            raise urllib.error.HTTPError(
                base + path, 500, "Internal Server Error", None,
                BytesIO(b'{"error":"schema mode is unsupported by this runner"}'),
            )
        assert data["format"] == "json"
        assert data["options"]["num_ctx"] >= 8192
        return {"message": {"content": json.dumps(response_data, ensure_ascii=False)}}

    monkeypatch.setattr(studio, "settings", lambda: {
        "model": "qwen-local:latest", "ollama_url": "http://127.0.0.1:11434",
    })
    monkeypatch.setattr(studio, "local_request", local_request)
    result = client.post("/api/studio/editor/text-to-video/storyboard", json={
        "original_request": "Video de 60 segundos sobre atención hospitalaria.",
        "requested_duration_seconds": 60, "requirements": {},
    })
    assert result.status_code == 200, result.text
    assert result.json()["method"] == "ollama_local_json_mode_validated"
    assert len(result.json()["segments"]) == 12
    assert round(sum(scene["duration_seconds"] for scene in result.json()["segments"]), 6) == 60
    assert max(scene["duration_seconds"] for scene in result.json()["segments"]) == 5
    assert len(calls) == 2
    assert FakeComfyUIVideo.calls == 0


def test_legacy_prompt_text_is_not_migrated_into_requirement_fields():
    script = Path(__file__).parents[2] / "backlot" / "ui" / "studio.js"
    source = script.read_text(encoding="utf-8")
    assert "migrateLegacy:true" not in source
    assert "brief.original_request=kept.join" not in source
    assert "t.brief.technical_plan={...t.brief.technical_plan,status:'local_model_required',segments:[]" in source
    assert "t.brief.technical_plan={status:'analysis_failed',segments:[]" in source

def test_studio_ui_keeps_project_scoped_text_to_video_contract():
    script = Path(__file__).parents[2] / "backlot" / "ui" / "studio.js"
    source = script.read_text(encoding="utf-8")
    assert source.startswith("const $=s=>document.querySelector")
    assert "state.identity?.restart_required!==false" in source
    assert "${textVideoRoot(pid)}/availability" in source
    assert "${textVideoRoot(pid)}/results" in source
    assert "${textVideoRoot(state.pid)}/requests/${encodeURIComponent(requestId)}/add" in source
    assert "body:{revision:state.edit.revision}" in source
    assert "Se conserva la solicitud" in source
    assert "state.selectedGeneratedRequestId" in source
    assert "saveTextVideoBrief" in source
    assert "allow_single_short_clip" in source
    assert "accept_silent_output" in source
    assert "/text-to-video/storyboard/availability" in source
    assert "/text-to-video/storyboard" in source
    assert "async function analyzeTextVideoStoryboard" in source
    assert "await loadTextVideoStoryboardAvailability()" in source
    assert "Analizar y proponer storyboard local" in (Path(__file__).parents[2] / "backlot" / "ui" / "studio.html").read_text(encoding="utf-8")
    assert "function textVideoProgressLabel(result)" in source
    assert "result.elapsed_seconds" in source
    assert "progress.max>0" in source



def test_text_video_flow_has_no_consent_checkboxes_and_preview_preserves_ratio():
    root = Path(__file__).parents[2] / "backlot" / "ui"
    html = (root / "studio.html").read_text(encoding="utf-8")
    script = (root / "studio.js").read_text(encoding="utf-8")
    css = (root / "studio.css").read_text(encoding="utf-8")
    assert "Crear vídeo" in html
    assert "text-video-plan-approved" not in html + script
    assert "text-video-allow-short" not in html + script
    assert "text-video-accept-silent" not in html + script
    assert "object-fit:contain" in css
