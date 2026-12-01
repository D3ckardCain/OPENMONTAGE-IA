"""Read-only preflight for the separate LongCat Avatar audio-driven flow.

This diagnostic compares the inventoried Diffusers checkpoints with the
existing Kijai ComfyUI canvas. It never queues a workflow or loads weights.
"""

from __future__ import annotations

import json
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

from tools.avatar.musetalk_lip_sync import _gpu_memory
from tools.base_tool import BaseTool, ToolResult, ToolStatus, ToolTier, ToolStability, ToolRuntime
from tools._comfyui.client import ComfyUIClient


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL_ROOT = Path(r"F:\OPENMONTAJE-IA\DESCARGAS_MODELOS\meituan-longcat--LongCat-Video-Avatar")
TEMPLATE_PATH = REPO_ROOT / "tools" / "_comfyui" / "reference_templates" / "longcat-avatar.ui.json"
TEMPLATE_REVISION = "a7439db30bed0c5b5fa437d77ae8a7bb220dfd00"
MODEL_REVISION = "e25e0323d9956e1b03f033828314e7a9214d8fcb"
COMFY_MODEL_NAMES = (
    "LongCat/LongCat-Avatar_bf16.safetensors",
    "LongCat_distill_lora_rank128_bf16.safetensors",
    "wav2vec2-chinese-base_fp16.safetensors",
    "Wan2_1_VAE_bf16.safetensors",
    "umt5-xxl-enc-bf16.safetensors",
    "MelBandRoformer_fp32.safetensors",
)
COMFY_INFERENCE_NODES = {
    "WanVideoModelLoader", "WanVideoLoraSelect", "WanVideoVAELoader",
    "WanVideoTextEncodeCached", "WanVideoEncode", "WanVideoDecode",
    "WanVideoSamplerv2", "WanVideoSchedulerv2", "WanVideoBlockSwap",
    "WanVideoTorchCompileSettings", "WanVideoLongCatAvatarExtendEmbeds",
    "Wav2VecModelLoader", "DownloadAndLoadWav2VecModel", "MultiTalkWav2VecEmbeds",
    "LoadImage", "LoadAudio", "VHS_VideoCombine", "MelBandRoFormerModelLoader",
    "MelBandRoFormerSampler", "ImageResizeKJv2", "ImageBatchExtendWithOverlap",
    "GetImageSizeAndCount", "GetImageRangeFromBatch", "INTConstant", "FloatConstant",
}
NATIVE_REQUIRED_MODULES = ("torch", "diffusers", "transformers", "longcat_video", "audio_separator")


def _is_longcat_base_model(path: Path) -> bool:
    """Recognize a LongCat-Video Diffusers directory using metadata only."""
    return all(
        (path / relative).is_file()
        for relative in (
            "model_index.json",
            "dit/config.json",
            "dit/diffusion_pytorch_model.safetensors.index.json",
        )
    )


def _resolve_longcat_base_model(model_root: Path, selected_model: Path) -> tuple[Path, bool]:
    """Find the base model beside Avatar or at an explicit configured path."""
    candidates: list[Path] = []
    configured = os.environ.get("OPENMONTAGE_LONGCAT_BASE_MODEL")
    if configured:
        candidates.append(Path(configured))
    candidates.extend(
        (
            model_root.parent / "meituan-longcat--LongCat-Video",
            model_root.parent / "LongCat-Video",
            selected_model.parent / "LongCat-Video",
        )
    )
    unique = list(dict.fromkeys(path.expanduser() for path in candidates))
    for candidate in unique:
        if _is_longcat_base_model(candidate):
            return candidate, True
    if unique:
        return unique[0], False
    return model_root.parent / "LongCat-Video", False


def longcat_native_report(*, model_root: Path, platform_name: str, modules: dict[str, bool],
                          source_dir: str | None, model_dir: str | None) -> dict[str, Any]:
    """Report prerequisites of the existing native adapter without loading it."""
    source_ready = bool(source_dir and Path(source_dir).is_dir())
    selected_model = Path(model_dir) if model_dir else model_root / "avatar_single"
    base_model, base_model_ready = _resolve_longcat_base_model(model_root, selected_model)
    reasons: list[str] = []
    if platform_name == "win32":
        reasons.append("El worker original LongCat exige Linux/WSL con CUDA/NCCL; el adaptador actual rechaza Windows nativo")
    if not source_ready:
        reasons.append("El adaptador nativo no tiene un source_dir existente configurado")
    missing_modules = sorted(name for name in NATIVE_REQUIRED_MODULES if not modules.get(name, False))
    if missing_modules:
        reasons.append("Faltan módulos requeridos en el Python del adaptador: " + ", ".join(missing_modules))
    if not base_model_ready:
        reasons.append(f"Falta el modelo base LongCat-Video esperado junto al paquete Avatar: {base_model}")
    reasons.append("El requisito de memoria VRAM del motor nativo no está validado; los GB de shards en disco no lo estiman")
    return {
        "available": False,
        "adapter_family": "longcat-avatar",
        "configured_model_dir": model_dir,
        "source_dir": source_dir,
        "source_dir_ready": source_ready,
        "platform": platform_name,
        "required_runtime": "Linux/WSL + CUDA + NCCL",
        "required_modules": dict(modules),
        "missing_modules": missing_modules,
        "base_longcat_video_path": str(base_model),
        "base_longcat_video_present": base_model_ready,
        "memory_requirement_validated": False,
        "reasons": reasons,
        "weights_loaded": False,
        "inference_run": False,
    }


def _native_runtime_modules() -> tuple[dict[str, bool], str | None, str | None]:
    """Inspect import specs and saved adapter routes; do not import ML packages."""
    try:
        from lib.model_adapters import configuration
        config = configuration("longcat-avatar")
        python = Path(config.get("python_executable") or sys.executable)
        source_dir = config.get("source_dir")
        if python.resolve() == Path(sys.executable).resolve():
            modules = {}
            for name in NATIVE_REQUIRED_MODULES:
                try:
                    modules[name] = importlib.util.find_spec(name) is not None
                except (ImportError, ModuleNotFoundError, ValueError):
                    modules[name] = False
        else:
            script = (
                "import importlib.util,json; names=" + repr(NATIVE_REQUIRED_MODULES) +
                "; print(json.dumps({n: importlib.util.find_spec(n) is not None for n in names}))"
            )
            completed = subprocess.run(
                [str(python), "-c", script], capture_output=True, text=True, timeout=15, check=True,
            )
            modules = json.loads(completed.stdout.strip().splitlines()[-1])
        return modules, source_dir, config.get("model_dir")
    except (OSError, subprocess.SubprocessError, ValueError, IndexError, ImportError):
        return {name: False for name in NATIVE_REQUIRED_MODULES}, None, None


def inspect_longcat_variants(model_root: Path) -> dict[str, Any]:
    variants: dict[str, Any] = {}
    for name in ("avatar_single", "avatar_multi"):
        folder = model_root / name
        config_path = folder / "config.json"
        index_path = folder / "diffusion_pytorch_model.safetensors.index.json"
        required_missing: list[str] = []
        shard_bytes = 0
        shard_names: list[str] = []
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            config = {}
            required_missing.append(config_path.name)
        try:
            index = json.loads(index_path.read_text(encoding="utf-8"))
            shard_names = sorted(set(index.get("weight_map", {}).values()))
            if not shard_names:
                required_missing.append(index_path.name + " (weight_map vacío)")
            for name_in_index in shard_names:
                shard = (folder / name_in_index).resolve()
                try:
                    shard.relative_to(folder.resolve())
                except ValueError:
                    required_missing.append(name_in_index + " (ruta fuera de variante)")
                    continue
                if not shard.is_file() or shard.stat().st_size <= 0:
                    required_missing.append(name_in_index)
                else:
                    shard_bytes += shard.stat().st_size
        except (OSError, json.JSONDecodeError, AttributeError):
            required_missing.append(index_path.name)
        variants[name] = {
            "path": str(folder),
            "model_class": config.get("_class_name"),
            "revision": MODEL_REVISION,
            "format": "Diffusers safetensors sharded",
            "audio_conditioning": "Wav2Vec2 base (Avatar v1.0)" if (model_root / "chinese-wav2vec2-base" / "pytorch_model.bin").is_file() else "unknown",
            "shard_count": len(shard_names),
            "shard_bytes": shard_bytes,
            "missing": required_missing,
            "complete_by_metadata": bool(shard_names) and not required_missing and config.get("_class_name") == "LongCatVideoAvatarTransformer3DModel",
            "content_integrity_verified": False,
            "integrity_check": "No se calculó SHA256; presencia y metadatos no demuestran que el contenido corresponda a esta variante oficial",
        }
    return variants


def _template_required_nodes() -> set[str]:
    if not TEMPLATE_PATH.is_file():
        return set(COMFY_INFERENCE_NODES)
    try:
        canvas = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set(COMFY_INFERENCE_NODES)
    return {
        str(node.get("type")) for node in canvas.get("nodes", [])
        if node.get("mode", 0) != 2 and node.get("type") not in {
            "GetNode", "SetNode", "Reroute", "PrimitiveNode", "Note", "MarkdownNote"
        }
    }


def longcat_comfy_report(
    *, model_root: Path, server_url: str, object_info: dict[str, Any] | None,
    connection_error: str | None = None, native_engine: dict[str, Any] | None = None,
) -> dict[str, Any]:
    variants = inspect_longcat_variants(model_root)
    required_nodes = _template_required_nodes()
    missing_nodes = sorted(required_nodes - set(object_info or {}))
    reasons: list[str] = []
    if not model_root.is_dir():
        reasons.append(f"No existe la carpeta LongCat Avatar: {model_root}")
    if connection_error:
        reasons.append(connection_error)
    if missing_nodes:
        reasons.append("El ComfyUI activo no ofrece nodos requeridos por la plantilla: " + ", ".join(missing_nodes))
    if not all(v["complete_by_metadata"] for v in variants.values()):
        reasons.append("Una o ambas variantes Diffusers tienen metadatos o fragmentos faltantes")
    reasons.append("Preflight ligero: no calcula SHA256 de los shards; se requiere verificación de contenido oficial antes de habilitar generación")
    reasons.append(
        "La plantilla usa pesos Kijai/WanVideoWrapper en formato ComfyUI; los archivos F: son "
        "modelos oficiales Diffusers fragmentados y no se pueden intercambiar sin conversión validada"
    )
    reasons.append("La conversión de la plantilla UI a API requiere los nodos activos; no se ha enviado ni encolado un workflow")
    memory = _gpu_memory()
    return {
        "available": False,
        "flow": "separate_audio_driven_video_generation",
        "model_repo_revision": MODEL_REVISION,
        "model_variants": variants,
        "content_integrity_verified": False,
        "official_sha256_verification_required_before_generation": True,
        "template_path": str(TEMPLATE_PATH),
        "template_source_revision": TEMPLATE_REVISION,
        "template_required_nodes": sorted(required_nodes),
        "missing_comfy_nodes": missing_nodes,
        "comfyui_url": server_url,
        "comfyui_reachable": object_info is not None,
        "comfyui_model_files_expected_by_template": list(COMFY_MODEL_NAMES),
        "comfyui_api_model_inventory": "no consultable: faltan los nodos de carga requeridos" if missing_nodes else "available from node schemas",
        "gpu": memory,
        "native_engine": native_engine or {"available": False, "inference_run": False, "weights_loaded": False},
        "raw_shard_footprint_bytes_per_variant": next(iter(variants.values()), {}).get("shard_bytes"),
        "raw_weight_footprint_is_not_vram_estimate": True,
        "reasons": reasons,
        "weights_loaded": False,
        "workflow_submitted": False,
    }


class LongCatAvatarPreflight(BaseTool):
    """Expose an honest, read-only diagnostic separate from MuseTalk lip-sync."""

    name = "longcat_avatar_preflight"
    version = "0.1.0"
    tier = ToolTier.ANALYZE
    capability = "avatar"
    provider = "longcat_avatar_local_comfyui"
    stability = ToolStability.EXPERIMENTAL
    runtime = ToolRuntime.LOCAL
    dependencies = []
    install_instructions = "Requiere el paquete de nodos de la plantilla, pesos compatibles con ese paquete y un preflight local satisfactorio."
    capabilities = ["audio_driven_video_generation", "local_model_diagnostics"]
    supports = {"offline": True, "diagnostic_only": True, "queues_workflows": False, "automatic_downloads": False}
    input_schema = {"type": "object", "properties": {"operation": {"type": "string", "enum": ["preflight"], "default": "preflight"}}, "additionalProperties": False}

    def diagnose(self) -> dict[str, Any]:
        model_root = Path(os.environ.get("OPENMONTAGE_LONGCAT_AVATAR_MODELS", str(DEFAULT_MODEL_ROOT)))
        modules, source_dir, model_dir = _native_runtime_modules()
        native = longcat_native_report(
            model_root=model_root, platform_name=sys.platform, modules=modules,
            source_dir=source_dir, model_dir=model_dir,
        )
        client = ComfyUIClient(capability="video")
        parsed = urlparse(client.server_url)
        local_host = parsed.hostname in {"127.0.0.1", "localhost", "::1"}
        object_info = None
        error = None
        if not local_host:
            error = "El preflight LongCat solo consulta ComfyUI local; se rechazó una URL no loopback"
        else:
            try:
                response = requests.get(f"{client.server_url}/object_info", timeout=5)
                response.raise_for_status()
                object_info = response.json()
            except (requests.RequestException, ValueError) as exc:
                error = f"ComfyUI local no ofrece /object_info: {exc}"
        return longcat_comfy_report(
            model_root=model_root, server_url=client.server_url,
            object_info=object_info, connection_error=error, native_engine=native,
        )

    def get_status(self) -> ToolStatus:
        return ToolStatus.AVAILABLE if self.diagnose()["available"] else ToolStatus.UNAVAILABLE

    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        return ToolResult(success=True, data=self.diagnose(), model="LongCat Avatar preflight")
