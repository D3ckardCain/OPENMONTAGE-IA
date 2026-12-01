"""Local MuseTalk video+audio post-processing adapter.

The doctor is deliberately metadata-only. Model execution happens only when
the registered tool is explicitly invoked with video, audio and output paths.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import threading
from pathlib import Path
from typing import Any

from tools.base_tool import (
    BaseTool,
    Determinism,
    ExecutionMode,
    ResourceProfile,
    ToolResult,
    ToolRuntime,
    ToolStability,
    ToolStatus,
    ToolTier,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE_REVISION = "0a89dec45a0192b824e3cf4daf96c239440c5ed8"
SOURCE_DIR = REPO_ROOT / ".runtime" / "musetalk" / "sources" / SOURCE_REVISION[:12]
RUNTIME_PYTHON = REPO_ROOT / ".runtime" / "musetalk" / "venv" / "Scripts" / "python.exe"
CUDA_RUNTIME_ROOT = REPO_ROOT / ".runtime" / "musetalk-cuda-rtx4060"
CUDA_RUNTIME_PYTHON = CUDA_RUNTIME_ROOT / "venv" / "Scripts" / "python.exe"
CUDA_RUNTIME_STATE = CUDA_RUNTIME_ROOT / "setup-state.json"
CUDA_RUNTIME_REPORT = CUDA_RUNTIME_ROOT / "cuda-compatibility-report.json"
DEFAULT_MODELS = REPO_ROOT / "DESCARGAS_MODELOS" / "TMElyralab--MuseTalk"
MINIMUM_VRAM_MB = 4096  # upstream README reports a Windows test at 4 GB in fp16


def _verified_cuda_runtime_python() -> Path | None:
    """Use the isolated 4060 runtime only after its installer GPU/MMCV smoke passed."""
    if os.name != "nt" or not CUDA_RUNTIME_PYTHON.is_file():
        return None
    try:
        state = json.loads(CUDA_RUNTIME_STATE.read_text(encoding="utf-8-sig"))
        report = json.loads(CUDA_RUNTIME_REPORT.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError):
        return None
    if (
        state.get("runtime") != "musetalk-cuda-rtx4060"
        or state.get("status") != "ready"
        or state.get("stage") != "cuda-smoke-passed"
        or state.get("source_revision") != SOURCE_REVISION
        or report.get("runtime") != "musetalk-cuda-rtx4060"
        or report.get("source_revision") != SOURCE_REVISION
        or report.get("torch") != "2.0.1+cu118"
        or report.get("torch_cuda_runtime") != "11.8"
        or report.get("cuda_available") is not True
        or report.get("mmcv") != "2.0.1"
        or report.get("mmcv_cuda_nms_smoke") is not True
        or report.get("mmlab_api_imported") is not True
        or report.get("musetalk_classes_imported") is not True
        or report.get("model_files_exist") is not True
        or report.get("model_inference_performed") is not False
        or "RTX 4060" not in str(report.get("gpu", ""))
    ):
        return None
    live_gpu = _gpu_memory()
    if not live_gpu.get("available") or "RTX 4060" not in str(live_gpu.get("name", "")):
        return None
    return CUDA_RUNTIME_PYTHON

REQUIRED_MODEL_FILES = (
    "musetalkV15/unet.pth",
    "musetalkV15/musetalk.json",
    "models/sd-vae/config.json",
    "models/sd-vae/diffusion_pytorch_model.bin",
    "models/whisper/config.json",
    "models/whisper/preprocessor_config.json",
    "models/whisper/pytorch_model.bin",
    "models/dwpose/dw-ll_ucoco_384.pth",
    "models/face-parse-bisent/79999_iter.pth",
    "models/face-parse-bisent/resnet18-5c106cde.pth",
    "models/face-parse-bisent/s3fd-619a316812.pth",
)


def _resolve_models_root() -> Path:
    """Find the registered MuseTalk download folder without moving model weights."""
    configured = os.environ.get("OPENMONTAGE_MUSETALK_MODELS")
    if configured:
        return Path(configured)

    candidates = [DEFAULT_MODELS]
    if os.name == "nt":
        candidates.extend(
            Path(value)
            for value in (
                r"D:\OPENMONTAJE-IA\DESCARGAS_MODELOS\TMElyralab--MuseTalk",
                r"D:\OPENMONTAGE-IA\DESCARGAS_MODELOS\TMElyralab--MuseTalk",
                r"C:\OPENMONTAJE-IA\DESCARGAS_MODELOS\TMElyralab--MuseTalk",
            )
        )

    def present_count(root: Path) -> int:
        return sum((root / relative).is_file() for relative in REQUIRED_MODEL_FILES)

    # Prefer a complete installation; otherwise report the most populated known
    # folder so the preflight points at the actual missing files.
    return max(candidates, key=lambda root: (present_count(root) == len(REQUIRED_MODEL_FILES), present_count(root)))


REQUIRED_DISTRIBUTIONS = (
    "torch", "torchvision", "diffusers", "transformers", "mmcv", "mmengine",
    "mmdet", "mmpose", "omegaconf", "opencv-python", "librosa",
)

_MODEL_LAYOUT_LOCK = threading.Lock()
_DWPOSE_CONFIG = "musetalk/utils/dwpose/rtmpose-l_8xb32-270e_coco-ubody-wholebody-384x288.py"
_DWPOSE_WEIGHTS = "models/dwpose/dw-ll_ucoco_384.pth"


def _ensure_upstream_model_layout(source_dir: Path, model_dir: Path) -> None:
    """Expose downloaded model files at MuseTalk's expected cwd-relative paths."""
    source_models = source_dir / "models"
    model_files = model_dir / "models"
    if not (source_dir / _DWPOSE_CONFIG).is_file():
        raise FileNotFoundError(f"Falta la configuración DWPose del código MuseTalk: {source_dir / _DWPOSE_CONFIG}")
    if not (model_files / "dwpose/dw-ll_ucoco_384.pth").is_file():
        raise FileNotFoundError(f"Faltan los pesos DWPose: {model_files / 'dwpose/dw-ll_ucoco_384.pth'}")

    with _MODEL_LAYOUT_LOCK:
        if source_models.is_dir():
            if (source_models / "dwpose/dw-ll_ucoco_384.pth").is_file():
                return
            raise FileExistsError(
                f"La carpeta {source_models} ya existe y no apunta a los modelos MuseTalk descargados"
            )
        if source_models.exists() or source_models.is_symlink():
            raise FileExistsError(f"La ruta de montaje MuseTalk ya existe y no es una carpeta válida: {source_models}")
        if os.name == "nt":
            env = os.environ.copy()
            env["OPENMONTAGE_MUSETALK_LINK_PATH"] = str(source_models)
            env["OPENMONTAGE_MUSETALK_TARGET_PATH"] = str(model_files)
            command = (
                "$ErrorActionPreference = 'Stop'; "
                'New-Item -ItemType Junction '
                '-Path "$env:OPENMONTAGE_MUSETALK_LINK_PATH" '
                '-Target "$env:OPENMONTAGE_MUSETALK_TARGET_PATH" | Out-Null'
            )
            result = subprocess.run(
                [
                    "powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive",
                    "-ExecutionPolicy", "Bypass", "-Command", command,
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            if result.returncode != 0 or not (source_models / "dwpose/dw-ll_ucoco_384.pth").is_file():
                detail = (result.stderr or result.stdout or "PowerShell no confirmó la unión").strip()
                raise OSError(f"No se pudo enlazar la carpeta de modelos MuseTalk: {detail}")
        else:
            source_models.symlink_to(model_files, target_is_directory=True)


def _metadata_versions(runtime_python: Path) -> dict[str, str]:
    """Read installed distribution metadata without importing model code."""
    site_packages = runtime_python.parent.parent / "Lib" / "site-packages"
    found: dict[str, str] = {}
    if not site_packages.is_dir():
        return found
    wanted = {name.lower().replace("_", "-") for name in REQUIRED_DISTRIBUTIONS}
    for metadata in site_packages.glob("*.dist-info/METADATA"):
        try:
            with metadata.open("r", encoding="utf-8", errors="replace") as stream:
                name = version = None
                for line in stream:
                    if line.startswith("Name: "):
                        name = line[6:].strip().lower().replace("_", "-")
                    elif line.startswith("Version: "):
                        version = line[9:].strip()
                    if name and version:
                        break
            if name in wanted and version:
                found[name] = version
        except OSError:
            continue
    return found


def _gpu_memory() -> dict[str, Any]:
    """Return driver-reported memory only; unavailable sensors remain null."""
    executable = shutil.which("nvidia-smi")
    if not executable:
        return {"name": None, "total_mb": None, "free_mb": None, "available": False}
    try:
        result = subprocess.run(
            [executable, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, check=True,
        )
        row = result.stdout.splitlines()[0].split(",")
        if len(row) != 3:
            raise ValueError("formato de nvidia-smi inesperado")
        return {"name": row[0].strip(), "total_mb": int(row[1]), "free_mb": int(row[2]), "available": True}
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return {"name": None, "total_mb": None, "free_mb": None, "available": False}


def _configured_binary(setting: str, command: str) -> str | None:
    """Honor Studio's existing saved executable route before checking PATH."""
    try:
        from lib.production_studio import settings
        configured = settings().get(setting)
    except Exception:
        configured = None
    if configured:
        candidate = Path(configured)
        if candidate.is_file():
            return str(candidate)
    return shutil.which(command)


def _cuda_runtime_available(runtime_python: Path, torch_version: str | None) -> bool | None:
    """Probe CUDA support in the isolated interpreter without loading weights."""
    if not torch_version or "+cpu" in torch_version.lower():
        return False if torch_version else None
    if not re.search(r"\+cu\d+", torch_version.lower()):
        return None
    try:
        result = subprocess.run(
            [str(runtime_python), "-c", "import torch; print('yes' if torch.cuda.is_available() else 'no')"],
            capture_output=True, text=True, timeout=15, check=True,
        )
        return result.stdout.strip().splitlines()[-1].strip() == "yes"
    except (OSError, subprocess.SubprocessError, IndexError):
        return False


def assess_musetalk(
    *, source_dir: Path, runtime_python: Path, model_dir: Path,
    ffmpeg: str | None, ffprobe: str | None, gpu: dict[str, Any],
    versions: dict[str, str] | None = None, cuda_runtime_available: bool | None = None,
) -> dict[str, Any]:
    """Evaluate files, environment and minimum resource checks without loading weights."""
    versions = versions if versions is not None else _metadata_versions(runtime_python)
    required_source = source_dir / "scripts" / "inference.py"
    missing = [str(model_dir / rel) for rel in REQUIRED_MODEL_FILES if not (model_dir / rel).is_file()]
    missing_packages = [name for name in REQUIRED_DISTRIBUTIONS if name not in versions]
    torch_version = versions.get("torch")
    torch_cuda_build = bool(torch_version and re.search(r"\+cu\d+", torch_version.lower()))
    if not torch_version:
        cuda_torch: bool | None = None
    elif "+cpu" in torch_version.lower() or not torch_cuda_build:
        cuda_torch = False
    elif cuda_runtime_available is None:
        cuda_torch = None
    else:
        cuda_torch = cuda_runtime_available

    reasons: list[str] = []
    if not runtime_python.is_file():
        reasons.append(f"No existe el Python aislado de MuseTalk: {runtime_python}")
    if not required_source.is_file():
        reasons.append(f"Falta el código de inferencia MuseTalk fijado: {required_source}")
    if missing:
        reasons.append("Faltan recursos de MuseTalk: " + ", ".join(missing))
    if missing_packages:
        reasons.append("Faltan dependencias en el runtime aislado: " + ", ".join(missing_packages))
    if not ffmpeg:
        reasons.append("FFmpeg no está en PATH; MuseTalk lo necesita para leer/escribir medios")
    if not ffprobe:
        reasons.append("FFprobe no está en PATH; no se puede validar que la salida conserve video y audio")
    if cuda_torch is False:
        if torch_version and "+cpu" in torch_version.lower():
            reasons.append(f"El runtime de MuseTalk usa PyTorch CPU ({torch_version}); no puede usar la GPU local")
        elif torch_cuda_build and cuda_runtime_available is False:
            reasons.append("PyTorch declara CUDA pero torch.cuda.is_available() es falso en el runtime aislado")
        elif not torch_cuda_build:
            reasons.append(f"El runtime de MuseTalk no declara una compilación CUDA de PyTorch ({torch_version or 'versión desconocida'})")
        else:
            reasons.append("No se pudo acreditar un runtime PyTorch CUDA operativo")
    elif cuda_torch is None:
        reasons.append("No se pudo acreditar que el PyTorch aislado tenga soporte CUDA")
    if gpu.get("total_mb") is None or gpu.get("free_mb") is None:
        reasons.append("Memoria GPU disponible desconocida; no se puede validar el requisito local")
    elif gpu["total_mb"] < MINIMUM_VRAM_MB or gpu["free_mb"] < MINIMUM_VRAM_MB:
        reasons.append(
            f"MuseTalk upstream se probó desde 4 GB VRAM en fp16; ahora hay "
            f"{gpu['free_mb']} MiB libres de {gpu['total_mb']} MiB"
        )

    version_dir = model_dir / "musetalkV15"
    return {
        "available": not reasons,
        "operation": "postprocess_video_with_audio",
        "model_variant": "MuseTalk 1.5 (v15)" if (version_dir / "unet.pth").is_file() and (version_dir / "musetalk.json").is_file() else "unknown",
        "source_revision": SOURCE_REVISION,
        "source_dir": str(source_dir),
        "runtime_python": str(runtime_python),
        "runtime_versions": versions,
        "cuda_torch": cuda_torch,
        "torch_cuda_build": torch_cuda_build,
        "gpu": gpu,
        "minimum_vram_mb_upstream_test": MINIMUM_VRAM_MB,
        "model_dir": str(model_dir),
        "missing_model_files": missing,
        "ffmpeg": ffmpeg,
        "ffprobe": ffprobe,
        "reasons": reasons,
        "weights_loaded": False,
        "inference_run": False,
    }


class MuseTalkLipSync(BaseTool):
    name = "musetalk_lip_sync"
    version = "0.2.0"
    tier = ToolTier.GENERATE
    capability = "avatar"
    provider = "musetalk_local"
    stability = ToolStability.EXPERIMENTAL
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.STOCHASTIC
    runtime = ToolRuntime.LOCAL_GPU
    dependencies = []  # examined in the isolated MuseTalk environment
    install_instructions = "Usa .runtime/musetalk-cuda-rtx4060 solo con smoke test verificado y RTX 4060 presente; si no, conserva el runtime aislado CPU. No descarga ni instala automáticamente."
    capabilities = ["lip_sync", "video_audio_postprocess", "audio_video_alignment"]
    agent_skills = ["ffmpeg"]
    supports = {
        "offline": True,
        "operation": "postprocess existing video mouth movements against supplied audio",
        "automatic_downloads": False,
        "no_silent_video_generation": True,
    }
    input_schema = {
        "type": "object",
        "properties": {
            "operation": {"type": "string", "enum": ["preflight", "postprocess"], "default": "preflight"},
            "video_path": {"type": "string"},
            "audio_path": {"type": "string"},
            "output_path": {"type": "string"},
            "use_float16": {"type": "boolean", "default": True},
            "timeout_seconds": {"type": "integer", "minimum": 60, "maximum": 7200, "default": 1800},
        },
        "additionalProperties": False,
    }
    resource_profile = ResourceProfile(cpu_cores=4, ram_mb=8192, vram_mb=MINIMUM_VRAM_MB, disk_mb=2048)
    idempotency_key_fields = ["video_path", "audio_path", "model_variant"]
    side_effects = ["writes a new lip-synced MP4 to output_path; never overwrites existing files"]
    user_visible_verification = ["Check the generated file contains video and audio streams and review sync quality"]

    def _locations(self) -> tuple[Path, Path, Path]:
        model_dir = _resolve_models_root()
        source_dir = Path(os.environ.get("OPENMONTAGE_MUSETALK_SOURCE", str(SOURCE_DIR)))
        default_python = _verified_cuda_runtime_python() or RUNTIME_PYTHON
        python = Path(os.environ.get("OPENMONTAGE_MUSETALK_PYTHON", str(default_python)))
        return source_dir, python, model_dir

    def diagnose(self) -> dict[str, Any]:
        source, python, models = self._locations()
        return assess_musetalk(
            source_dir=source,
            runtime_python=python,
            model_dir=models,
            ffmpeg=_configured_binary("ffmpeg_path", "ffmpeg"),
            ffprobe=_configured_binary("ffprobe_path", "ffprobe"),
            gpu=_gpu_memory(),
            cuda_runtime_available=_cuda_runtime_available(python, _metadata_versions(python).get("torch")),
        )

    def get_status(self) -> ToolStatus:
        return ToolStatus.AVAILABLE if self.diagnose()["available"] else ToolStatus.UNAVAILABLE

    def estimate_cost(self, inputs: dict[str, Any]) -> float:
        return 0.0

    def estimate_runtime(self, inputs: dict[str, Any]) -> float:
        return 300.0

    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        report = self.diagnose()
        if inputs.get("operation", "preflight") == "preflight":
            return ToolResult(success=True, data=report, model="MuseTalk 1.5")
        if not report["available"]:
            return ToolResult(success=False, data={"preflight": report}, error="MuseTalk no está listo: " + "; ".join(report["reasons"]))

        video = Path(str(inputs.get("video_path", ""))).resolve()
        audio = Path(str(inputs.get("audio_path", ""))).resolve()
        output = Path(str(inputs.get("output_path", ""))).resolve()
        if not video.is_file() or not audio.is_file():
            return ToolResult(success=False, error="Se requieren un video fuente y un archivo de audio existentes")
        if not output.is_absolute() or output.suffix.lower() != ".mp4":
            return ToolResult(success=False, error="output_path debe ser una ruta absoluta con extensión .mp4")
        if output.exists():
            return ToolResult(success=False, error=f"La salida ya existe; no se sobrescribe: {output}")
        if not output.parent.is_dir():
            return ToolResult(success=False, error=f"No existe la carpeta de salida del proyecto: {output.parent}")

        source, python, models = self._locations()
        supported_video = {".mp4", ".avi", ".mov", ".flv", ".mkv"}
        supported_audio = {".wav", ".mp3", ".m4a", ".flac", ".ogg"}
        if video.suffix.lower() not in supported_video or audio.suffix.lower() not in supported_audio:
            return ToolResult(success=False, error="MuseTalk requiere video MP4/AVI/MOV/FLV/MKV y audio WAV/MP3/M4A/FLAC/OGG")

        started = time.monotonic()
        jobs_root = REPO_ROOT / ".runtime" / "musetalk" / "jobs"
        jobs_root.mkdir(parents=True, exist_ok=True)
        work_root = Path(tempfile.mkdtemp(prefix="job-", dir=jobs_root))
        output_created = False
        try:
            # Upstream calls ffmpeg through shell strings. Stage the two inputs
            # under fixed, shell-safe names in the isolated runtime directory.
            staged_video = work_root / ("input-video" + video.suffix.lower())
            staged_audio = work_root / ("driving-audio" + audio.suffix.lower())
            shutil.copy2(video, staged_video)
            shutil.copy2(audio, staged_audio)
            result_dir = work_root / "results"
            config_path = work_root / "inference.yaml"
            config_path.write_text(json.dumps({"task_0": {
                "video_path": str(staged_video), "audio_path": str(staged_audio), "result_name": "musetalk-result.mp4",
            }}), encoding="utf-8")
            env = os.environ.copy()
            old_pythonpath = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = str(source) + (os.pathsep + old_pythonpath if old_pythonpath else "")
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONUTF8"] = "1"
            ffmpeg = report["ffmpeg"]
            args = [
                str(python), "-m", "scripts.inference",
                "--inference_config", str(config_path),
                "--result_dir", str(result_dir),
                "--unet_model_path", str(models / "musetalkV15" / "unet.pth"),
                "--unet_config", str(models / "musetalkV15" / "musetalk.json"),
                "--whisper_dir", str(models / "models" / "whisper"),
                "--vae_type", "sd-vae",
                "--ffmpeg_path", str(Path(ffmpeg).parent),
                "--version", "v15", "--batch_size", "4",
            ]
            if inputs.get("use_float16", True):
                args.append("--use_float16")
            _ensure_upstream_model_layout(source, models)
            completed = subprocess.run(
                args, cwd=source, env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace",
                timeout=int(inputs.get("timeout_seconds", 1800)), check=False,
            )
            stdout_tail = (completed.stdout or "").replace("\r", "\n").strip()[-420:]
            stderr_tail = (completed.stderr or "").replace("\r", "\n").strip()[-260:]
            output_log = "\n".join(
                label + ": " + value for label, value in (
                    ("stdout final", stdout_tail), ("stderr final", stderr_tail),
                ) if value
            ) or "MuseTalk no devolvió detalles del proceso"
            if completed.returncode:
                return ToolResult(
                    success=False,
                    error=f"MuseTalk terminó con código {completed.returncode}: {output_log}",
                )
            generated = result_dir / "v15" / "musetalk-result.mp4"
            if not generated.is_file() or generated.stat().st_size <= 0:
                all_mp4 = [
                    path for path in result_dir.rglob("*.mp4")
                    if path.is_file()
                ]
                candidates = [
                    path for path in all_mp4
                    if path.stat().st_size > 0
                    and not path.name.startswith("temp_")
                    and not path.name.endswith("_concat.mp4")
                ]
                if len(candidates) == 1:
                    generated = candidates[0]
                else:
                    found = ", ".join(
                        f"{path.relative_to(result_dir)} ({path.stat().st_size} bytes)"
                        for path in all_mp4
                    ) or "ninguno"
                    return ToolResult(
                        success=False,
                        error=(
                            "MuseTalk no produjo el MP4 final. "
                            f"Archivos MP4 encontrados: {found}. {output_log}"
                        ),
                    )
            probe = subprocess.run(
                [report["ffprobe"], "-v", "error", "-show_streams", "-show_format", "-of", "json", str(generated)],
                capture_output=True, text=True, timeout=30, check=True,
            )
            metadata = json.loads(probe.stdout)
            kinds = {stream.get("codec_type") for stream in metadata.get("streams", [])}
            if not {"video", "audio"}.issubset(kinds):
                return ToolResult(success=False, error="La salida de MuseTalk no contiene simultáneamente audio y video")
            # Exclusive create prevents a race from replacing an existing
            # project file. A partial file is removed only if this call made it.
            with output.open("xb") as target:
                output_created = True
                with generated.open("rb") as source_file:
                    shutil.copyfileobj(source_file, target)
            shutil.copystat(generated, output)
            return ToolResult(
                success=True,
                data={"model": "MuseTalk 1.5", "source_video": str(video), "driving_audio": str(audio),
                      "output": str(output), "streams": sorted(kinds), "ffprobe": metadata},
                artifacts=[str(output)], duration_seconds=round(time.monotonic() - started, 2), model="MuseTalk 1.5",
            )
        except subprocess.TimeoutExpired:
            if output_created:
                output.unlink(missing_ok=True)
            return ToolResult(success=False, error="MuseTalk superó el límite de tiempo; no se reenvió ni reintentó automáticamente")
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            if output_created:
                output.unlink(missing_ok=True)
            return ToolResult(success=False, error=f"Error en posproceso MuseTalk: {exc}")
        finally:
            shutil.rmtree(work_root, ignore_errors=True)
