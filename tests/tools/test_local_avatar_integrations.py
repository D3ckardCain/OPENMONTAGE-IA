"""Focused offline contracts for local avatar adapters; never loads weights."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.avatar.lip_sync import LipSync
from tools.avatar.longcat_avatar_preflight import (
    NATIVE_REQUIRED_MODULES,
    inspect_longcat_variants,
    longcat_comfy_report,
    longcat_native_report,
)
from tools.avatar.musetalk_lip_sync import (
    REQUIRED_DISTRIBUTIONS,
    REQUIRED_MODEL_FILES,
    MuseTalkLipSync,
    assess_musetalk,
)
from tools.avatar import musetalk_lip_sync
from tools.base_tool import ToolStatus
from tools.tool_registry import ToolRegistry
import tools.avatar.longcat_avatar_preflight as longcat_module
import tools.avatar.musetalk_lip_sync as musetalk_module


class LocalAvatarIntegrationTests(unittest.TestCase):
    def test_musetalk_preflight_distinguishes_cpu_runtime_from_gpu(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            (source / "scripts").mkdir(parents=True)
            (source / "scripts" / "inference.py").write_text("# fixture only", encoding="utf-8")
            runtime = root / "python.exe"
            runtime.write_bytes(b"fixture")
            models = root / "models"
            for relative in REQUIRED_MODEL_FILES:
                path = models / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"fixture")
            packages = {name: "1.0" for name in REQUIRED_DISTRIBUTIONS}
            packages["torch"] = "2.0.1+cpu"
            common = dict(source_dir=source, runtime_python=runtime, model_dir=models,
                          ffmpeg="ffmpeg.exe", ffprobe="ffprobe.exe",
                          gpu={"name": "fixture GPU", "total_mb": 8192, "free_mb": 7000, "available": True})

            cpu = assess_musetalk(**common, versions=packages)
            self.assertFalse(cpu["available"])
            self.assertIs(cpu["cuda_torch"], False)
            self.assertTrue(any("PyTorch CPU" in reason for reason in cpu["reasons"]))
            self.assertFalse(cpu["weights_loaded"])
            self.assertFalse(cpu["inference_run"])

            packages["torch"] = "2.0.1+cu117"
            cuda = assess_musetalk(**common, versions=packages, cuda_runtime_available=True)
            self.assertTrue(cuda["available"])
            self.assertIs(cuda["cuda_torch"], True)
            self.assertEqual(cuda["model_variant"], "MuseTalk 1.5 (v15)")

            unavailable_cuda = assess_musetalk(**common, versions=packages, cuda_runtime_available=False)
            self.assertFalse(unavailable_cuda["available"])
            self.assertTrue(any("torch.cuda.is_available() es falso" in reason for reason in unavailable_cuda["reasons"]))

            unchecked_cuda = assess_musetalk(**common, versions=packages)
            self.assertFalse(unchecked_cuda["available"])
            self.assertIsNone(unchecked_cuda["cuda_torch"])

    def test_musetalk_preflight_reports_exact_missing_resources(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            report = assess_musetalk(
                source_dir=root / "missing-source",
                runtime_python=root / "missing-python.exe",
                model_dir=root / "missing-models",
                ffmpeg=None,
                ffprobe=None,
                gpu={"name": None, "total_mb": None, "free_mb": None, "available": False},
                versions={},
            )
        self.assertFalse(report["available"])
        self.assertEqual(len(report["missing_model_files"]), len(REQUIRED_MODEL_FILES))
        self.assertTrue(any("torch" in reason for reason in report["reasons"]))
        self.assertFalse(report["inference_run"])

    def test_musetalk_postprocess_does_not_start_when_preflight_fails(self):
        tool = MuseTalkLipSync()
        with patch.object(tool, "diagnose", return_value={"available": False, "reasons": ["CPU-only"]}), \
             patch.object(musetalk_lip_sync.subprocess, "run") as run:
            result = tool.execute({"operation": "postprocess"})
        self.assertFalse(result.success)
        self.assertIn("CPU-only", result.error)
        run.assert_not_called()

    def test_musetalk_postprocess_never_overwrites_existing_output(self):
        tool = MuseTalkLipSync()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            video = root / "source.mp4"
            audio = root / "voice.wav"
            output = root / "existing.mp4"
            video.write_bytes(b"synthetic video placeholder")
            audio.write_bytes(b"synthetic audio placeholder")
            output.write_bytes(b"preserve this")
            with patch.object(tool, "diagnose", return_value={"available": True}), \
                 patch.object(musetalk_lip_sync.subprocess, "run") as run:
                result = tool.execute({"operation": "postprocess", "video_path": str(video),
                                       "audio_path": str(audio), "output_path": str(output)})
            self.assertFalse(result.success)
            self.assertIn("no se sobrescribe", result.error)
            self.assertEqual(output.read_bytes(), b"preserve this")
            run.assert_not_called()

    def test_longcat_report_identifies_single_multi_as_sharded_diffusers_not_comfy_weights(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for variant in ("avatar_single", "avatar_multi"):
                folder = root / variant
                folder.mkdir()
                (folder / "config.json").write_text(json.dumps({"_class_name": "LongCatVideoAvatarTransformer3DModel"}), encoding="utf-8")
                shard_name = "diffusion_pytorch_model-00001-of-00006.safetensors"
                (folder / shard_name).write_bytes(b"fixture only")
                (folder / "diffusion_pytorch_model.safetensors.index.json").write_text(
                    json.dumps({"weight_map": {"weight": shard_name}}), encoding="utf-8")

            variants = inspect_longcat_variants(root)
            self.assertTrue(variants["avatar_single"]["complete_by_metadata"])
            self.assertTrue(variants["avatar_multi"]["complete_by_metadata"])
            self.assertEqual(variants["avatar_single"]["format"], "Diffusers safetensors sharded")
            self.assertEqual(variants["avatar_single"]["audio_conditioning"], "unknown")

            report = longcat_comfy_report(model_root=root, server_url="http://127.0.0.1:8188",
                                          object_info={}, connection_error=None)
            self.assertEqual(report["flow"], "separate_audio_driven_video_generation")
            self.assertTrue(report["missing_comfy_nodes"])
            self.assertFalse(report["available"])
            self.assertFalse(report["weights_loaded"])
            self.assertFalse(report["workflow_submitted"])
            self.assertTrue(report["raw_weight_footprint_is_not_vram_estimate"])

    def test_longcat_native_route_reports_windows_and_unvalidated_memory(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            report = longcat_native_report(
                model_root=root,
                platform_name="win32",
                modules={name: True for name in NATIVE_REQUIRED_MODULES},
                source_dir=str(root / "missing-source"),
                model_dir=None,
            )
        self.assertFalse(report["available"])
        self.assertTrue(any("Linux/WSL" in reason for reason in report["reasons"]))
        self.assertTrue(any("source_dir" in reason for reason in report["reasons"]))
        self.assertFalse(report["memory_requirement_validated"])
        self.assertFalse(report["weights_loaded"])
        self.assertFalse(report["inference_run"])

    def test_wav2lip_does_not_report_available_from_directory_alone(self):
        with tempfile.TemporaryDirectory() as temp:
            model_dir = Path(temp) / "Wav2Lip"
            model_dir.mkdir()
            (model_dir / "inference.py").write_text("# fixture", encoding="utf-8")
            with patch.dict(os.environ, {"WAV2LIP_PATH": str(model_dir)}):
                self.assertEqual(LipSync().get_status(), ToolStatus.UNAVAILABLE)

    def test_wav2lip_commercial_use_fails_closed_without_reviewed_license(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("WAV2LIP_COMMERCIAL_LICENSE_REVIEWED", None)
            os.environ.pop("WAV2LIP_COMMERCIAL_LICENSE_PATH", None)
            result = LipSync().execute({"usage_type": "commercial"})
        self.assertFalse(result.success)
        self.assertIn("comercial bloqueado", result.error)
        self.assertIn("no comercial", result.error)

    def test_musetalk_is_registered_as_postprocess_separate_from_longcat(self):
        musetalk = MuseTalkLipSync()
        self.assertIn("video_audio_postprocess", musetalk.capabilities)
        self.assertNotIn("audio_driven_video_generation", musetalk.capabilities)
        with patch.object(musetalk, "diagnose", return_value={"available": False}):
            self.assertFalse(musetalk.get_info()["supports"]["automatic_downloads"])

        registry = ToolRegistry()
        self.assertEqual(registry.register_module(musetalk_module), ["musetalk_lip_sync"])
        self.assertEqual(registry.register_module(longcat_module), ["longcat_avatar_preflight"])
        self.assertIsNot(registry.get("musetalk_lip_sync"), registry.get("longcat_avatar_preflight"))
