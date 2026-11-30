[CmdletBinding()]
param(
    [string]$RepoRoot = "",
    [string]$PythonExe = "",
    [string]$ModelsRoot = ""
)

$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($RepoRoot)) {
    $scriptDirectory = $PSScriptRoot
    if ([string]::IsNullOrWhiteSpace($scriptDirectory)) {
        $scriptPath = $MyInvocation.MyCommand.Path
        if (-not [string]::IsNullOrWhiteSpace($scriptPath)) {
            $scriptDirectory = Split-Path -Parent $scriptPath
        }
    }
    if ([string]::IsNullOrWhiteSpace($scriptDirectory)) {
        $RepoRoot = (Get-Location).Path
    } else {
        $RepoRoot = (Resolve-Path -LiteralPath (Join-Path $scriptDirectory "..")).Path
    }
} else {
    $RepoRoot = (Resolve-Path -LiteralPath $RepoRoot).Path
}
$SourceRevision = "0a89dec45a0192b824e3cf4daf96c239440c5ed8"
$SourceRoot = Join-Path $RepoRoot ".runtime\musetalk\sources\0a89dec45a01"
$RuntimeRoot = Join-Path $RepoRoot ".runtime\musetalk-cuda-rtx4060"
$VenvRoot = Join-Path $RuntimeRoot "venv"
$VenvPython = Join-Path $VenvRoot "Scripts\python.exe"
$StatePath = Join-Path $RuntimeRoot "setup-state.json"
$ReportPath = Join-Path $RuntimeRoot "cuda-compatibility-report.json"
$TorchIndex = "https://download.pytorch.org/whl/cu118"
$MmcvIndex = "https://download.openmmlab.com/mmcv/dist/cu118/torch2.0/index.html"

function Save-State([string]$Status, [string]$Stage, [string]$ErrorText = "") {
    $state = [ordered]@{
        schema_version = 1
        runtime = "musetalk-cuda-rtx4060"
        source_revision = $SourceRevision
        status = $Status
        stage = $Stage
        error = $ErrorText
        updated_at = [DateTime]::UtcNow.ToString("o")
    }
    $state | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $StatePath -Encoding UTF8
}

function Invoke-Pip([string[]]$Arguments) {
    & $VenvPython -m pip @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "pip falló (código $LASTEXITCODE): $($Arguments -join ' ')"
    }
}

function Test-Models([string]$Root) {
    $required = @(
        "musetalkV15\unet.pth",
        "musetalkV15\musetalk.json",
        "models\sd-vae\config.json",
        "models\sd-vae\diffusion_pytorch_model.bin",
        "models\whisper\config.json",
        "models\whisper\preprocessor_config.json",
        "models\whisper\pytorch_model.bin",
        "models\dwpose\dw-ll_ucoco_384.pth",
        "models\face-parse-bisent\79999_iter.pth",
        "models\face-parse-bisent\resnet18-5c106cde.pth",
        "models\face-parse-bisent\s3fd-619a316812.pth"
    )
    $missing = @($required | Where-Object { -not (Test-Path -LiteralPath (Join-Path $Root $_) -PathType Leaf) })
    return [pscustomobject]@{ Missing = $missing; RequiredCount = $required.Count }
}

$transcriptStarted = $false
try {
    if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
        throw "Este instalador requiere Windows PowerShell o PowerShell sobre Windows."
    }
    if (-not (Test-Path -LiteralPath $SourceRoot -PathType Container)) {
        throw "No encuentro el código MuseTalk fijado en: $SourceRoot"
    }

    $candidateModels = @()
    if ($ModelsRoot) {
        $candidateModels += $ModelsRoot
    } else {
        $candidateModels += @(
            "D:\OPENMONTAJE-IA\DESCARGAS_MODELOS\TMElyralab--MuseTalk",
            "C:\OPENMONTAGE-IA\DESCARGAS_MODELOS\TMElyralab--MuseTalk"
        )
    }
    $chosenModels = $null
    foreach ($candidate in $candidateModels) {
        if (Test-Path -LiteralPath $candidate -PathType Container) {
            $check = Test-Models $candidate
            if ($check.Missing.Count -eq 0) {
                $chosenModels = (Resolve-Path -LiteralPath $candidate).Path
                break
            }
        }
    }
    if (-not $chosenModels) {
        throw "No localicé los 11 archivos de pesos/configuración MuseTalk. No se descargaron pesos porque el inventario los registró en D:. Revisa D:\OPENMONTAJE-IA\DESCARGAS_MODELOS\TMElyralab--MuseTalk o indica -ModelsRoot."
    }

    $nvidiaSmi = Get-Command "nvidia-smi.exe" -ErrorAction SilentlyContinue
    if (-not $nvidiaSmi) { $nvidiaSmi = Get-Command "nvidia-smi" -ErrorAction SilentlyContinue }
    if (-not $nvidiaSmi) {
        throw "No se encuentra nvidia-smi. Instala/actualiza el controlador NVIDIA desde NVIDIA y vuelve a ejecutar; no instalaré el driver ni el CUDA Toolkit a ciegas."
    }
    $gpuLines = @(& $nvidiaSmi.Source "--query-gpu=name,driver_version,memory.total" "--format=csv,noheader")
    if ($LASTEXITCODE -ne 0 -or $gpuLines.Count -eq 0) {
        throw "nvidia-smi no pudo consultar la GPU."
    }
    $gpuFields = @($gpuLines[0] -split "," | ForEach-Object { $_.Trim() })
    if ($gpuFields.Count -lt 3 -or $gpuFields[0] -notmatch "RTX 4060") {
        throw "La GPU detectada no coincide con la RTX 4060 esperada: $($gpuLines[0])"
    }
    $driverVersion = [Version]$gpuFields[1]
    if ($driverVersion -lt [Version]"522.06") {
        throw "El driver $driverVersion es anterior al mínimo 522.06 para CUDA 11.8. Actualiza el driver NVIDIA y vuelve a ejecutar."
    }

    if (-not $PythonExe) {
        $pyLauncher = Get-Command "py.exe" -ErrorAction SilentlyContinue
        if ($pyLauncher) {
            $foundPython = @(& $pyLauncher.Source "-3.11" "-c" "import sys; print(sys.executable)")
            if ($LASTEXITCODE -eq 0 -and $foundPython.Count -gt 0) {
                $PythonExe = $foundPython[-1].Trim()
            }
        }
        if (-not $PythonExe) {
            $pythonCommand = Get-Command "python.exe" -ErrorAction SilentlyContinue
            if ($pythonCommand) { $PythonExe = $pythonCommand.Source }
        }
    }
    if (-not $PythonExe -or -not (Test-Path -LiteralPath $PythonExe -PathType Leaf)) {
        throw "No encuentro Python 3.11 x64. Instala Python 3.11 (64 bits) y vuelve a ejecutar."
    }
    $pythonCheck = @(& $PythonExe "-c" "import sys,struct; print(f'{sys.version_info.major}.{sys.version_info.minor};{struct.calcsize(chr(80))*8};{sys.executable}')")
    if ($LASTEXITCODE -ne 0 -or $pythonCheck.Count -eq 0 -or $pythonCheck[-1] -notmatch "^3\.11;64;") {
        throw "Se requiere Python 3.11 de 64 bits. Detectado: $($pythonCheck -join ' ')"
    }

    $ffmpegCandidates = @()
    $ffmpegCommand = Get-Command "ffmpeg.exe" -ErrorAction SilentlyContinue
    if ($ffmpegCommand) { $ffmpegCandidates += $ffmpegCommand.Source }
    $ffmpegCandidates += "D:\OPENMONTAJE-IA\HERRAMIENTAS\FFmpeg\ffmpeg-9.0.2-essentials_build\bin\ffmpeg.exe"
    $ffmpeg = $ffmpegCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    if (-not $ffmpeg) {
        throw "No encuentro ffmpeg.exe. El inventario lo ubicó en D:\OPENMONTAJE-IA\HERRAMIENTAS\FFmpeg\ffmpeg-9.0.2-essentials_build\bin."
    }

    $driveName = ([IO.Path]::GetPathRoot($RepoRoot)).Substring(0, 1)
    $freeBytes = (Get-PSDrive -Name $driveName).Free
    $minimumBytes = 12GB
    if ($freeBytes -lt $minimumBytes) {
        throw "C: necesita al menos 12 GB libres para el entorno CUDA. Libres: $([math]::Round($freeBytes / 1GB, 1)) GB."
    }

    if (Test-Path -LiteralPath $RuntimeRoot -PathType Container) {
        if (-not (Test-Path -LiteralPath $StatePath -PathType Leaf)) {
            throw "Ya existe $RuntimeRoot sin el marcador de este instalador. No lo modificaré."
        }
        $existingState = Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json
        if ($existingState.runtime -ne "musetalk-cuda-rtx4060" -or $existingState.source_revision -ne $SourceRevision) {
            throw "El entorno existente no pertenece a esta versión del instalador. Se conserva intacto."
        }
    } else {
        New-Item -ItemType Directory -Path $RuntimeRoot | Out-Null
        Save-State "installing" "preflight-complete"
    }

    $transcriptPath = Join-Path $RuntimeRoot "install.log"
    Start-Transcript -LiteralPath $transcriptPath -Append | Out-Null
    $transcriptStarted = $true

    Write-Host "MuseTalk CUDA / RTX 4060"
    Write-Host "GPU: $($gpuFields[0]); driver $driverVersion; $($gpuFields[2])"
    Write-Host "Python base: $PythonExe"
    Write-Host "Pesos existentes: $chosenModels"
    Write-Host "Runtime aislado: $RuntimeRoot"
    Write-Host "FFmpeg: $ffmpeg"
    Write-Host "El entorno CPU actual no se modifica. Los pesos existentes no se vuelven a descargar."

    if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
        Save-State "installing" "create-venv"
        & $PythonExe -m venv $VenvRoot
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
            throw "No se pudo crear el entorno Python aislado."
        }
    }

    Save-State "installing" "pip-tools"
    Invoke-Pip @("install", "--disable-pip-version-check", "--no-cache-dir", "pip==24.0", "setuptools==69.5.1", "wheel==0.43.0")

    Save-State "installing" "pytorch-cuda-11.8"
    Invoke-Pip @("install", "--disable-pip-version-check", "--no-cache-dir", "--index-url", $TorchIndex, "torch==2.0.1+cu118", "torchvision==0.15.2+cu118", "torchaudio==2.0.2+cu118")

    Save-State "installing" "mmcv-cuda-wheel"
    Invoke-Pip @("install", "--disable-pip-version-check", "--no-cache-dir", "--find-links", $MmcvIndex, "mmcv==2.0.1")

    Save-State "installing" "musetalk-dependencies"
    $dependencyFile = Join-Path $RepoRoot "requirements\musetalk-cuda-4060.txt"
    if (-not (Test-Path -LiteralPath $dependencyFile -PathType Leaf)) {
        throw "Falta el archivo de dependencias $dependencyFile"
    }
    Invoke-Pip @("install", "--disable-pip-version-check", "--no-cache-dir", "--requirement", $dependencyFile)

    Save-State "verifying" "cuda-and-mmlab-smoke"
    $verifyPath = Join-Path $RuntimeRoot "verify_musetalk_cuda.py"
    $verify = @'
import json, sys
from pathlib import Path
import torch
import mmcv
from mmcv.ops import nms
from mmpose.apis import init_model
sys.path.insert(0, str(Path(sys.argv[1])))
import musetalk.models.unet
import musetalk.models.vae
from musetalk.utils.utils import get_file_type
assert torch.__version__.startswith("2.0.1")
assert torch.version.cuda == "11.8", torch.version.cuda
assert torch.cuda.is_available(), "torch.cuda.is_available() is false"
assert torch.cuda.device_count() >= 1
device = torch.device("cuda:0")
boxes = torch.tensor([[0., 0., 10., 10.], [1., 1., 9., 9.]], device=device)
scores = torch.tensor([0.9, 0.8], device=device)
_, keep = nms(boxes, scores, 0.5)
torch.cuda.synchronize(device)
assert keep.numel() == 1, keep
assert get_file_type("synthetic.wav") == "unsupported"
assert get_file_type("synthetic.mp4") == "video"
report = {
    "schema_version": 1,
    "runtime": "musetalk-cuda-rtx4060",
    "source_revision": "0a89dec45a0192b824e3cf4daf96c239440c5ed8",
    "python": sys.version.split()[0],
    "torch": torch.__version__,
    "torch_cuda_runtime": torch.version.cuda,
    "cuda_available": torch.cuda.is_available(),
    "gpu": torch.cuda.get_device_name(0),
    "gpu_capability": list(torch.cuda.get_device_capability(0)),
    "mmcv": mmcv.__version__,
    "mmlab_api_imported": True,
    "mmcv_cuda_nms_smoke": True,
    "musetalk_classes_imported": True,
    "model_files_exist": True,
    "model_inference_performed": False,
    "weights_loaded": False,
    "created_content": False
}
Path(sys.argv[3]).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
print(json.dumps(report))
'@
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($verifyPath, $verify, $utf8NoBom)
    & $VenvPython $verifyPath $SourceRoot $chosenModels $ReportPath
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $ReportPath -PathType Leaf)) {
        throw "Falló la verificación CUDA/MuseTalk. El log y el entorno parcial se conservaron en $RuntimeRoot."
    }

    $finalReport = Get-Content -LiteralPath $ReportPath -Raw | ConvertFrom-Json
    if (-not $finalReport.cuda_available -or -not $finalReport.mmcv_cuda_nms_smoke -or $finalReport.gpu -notmatch "RTX 4060") {
        throw "La verificación no confirmó CUDA y MMCV en la RTX 4060. El entorno se conserva y no se activa."
    }
    Save-State "ready" "cuda-smoke-passed"
    Write-Host ""
    Write-Host "ENTORNO CUDA PREPARADO Y VERIFICADO (smoke test; sin inferencia MuseTalk)." -ForegroundColor Green
    Write-Host "Informe: $ReportPath"
    Write-Host "El entorno CPU anterior sigue intacto. Este script no cambia el runtime activo de Studio."
}
catch {
    if (Test-Path -LiteralPath $RuntimeRoot -PathType Container) {
        try { Save-State "failed" "error" $_.Exception.Message } catch {}
    }
    Write-Error $_
    exit 1
}
finally {
    if ($transcriptStarted) {
        Stop-Transcript | Out-Null
    }
}
