# Entorno CUDA de MuseTalk para RTX 4060 (Windows)

## Qué prepara

El instalador `scripts/setup_musetalk_cuda_windows.ps1` crea un entorno independiente en:

```text
C:\OPENMONTAGE-IA\.runtime\musetalk-cuda-rtx4060\venv
```

Usa Python 3.11 de 64 bits, PyTorch 2.0.1 con CUDA 11.8, MMCV 2.0.1 y las dependencias fijadas en `requirements/musetalk-cuda-4060.txt`. Comprueba que la GPU sea una RTX 4060 y que el driver NVIDIA sea 522.06 o posterior. No instala el CUDA Toolkit: el runtime CUDA necesario viene dentro de los wheels de PyTorch; sí necesita un controlador NVIDIA compatible.

No reemplaza `.runtime\musetalk\venv` (CPU), no instala en el Python general ni cambia el entorno activo de Studio.

## Descargas

El inventario local del 30 de noviembre de 2026 ya registra el código MuseTalk fijado en `C:\OPENMONTAGE-IA\.runtime\musetalk\sources\0a89dec45a01`, los 11 archivos de pesos/configuración en:

```text
D:\OPENMONTAJE-IA\DESCARGAS_MODELOS\TMElyralab--MuseTalk
```

y FFmpeg 9.0.2 en `D:\OPENMONTAJE-IA\HERRAMIENTAS\FFmpeg\ffmpeg-9.0.2-essentials_build\bin`. Por eso el instalador no vuelve a descargar esos archivos grandes. Antes de instalar verifica que existan; la verificación de inventario previa fue por nombre/ruta, no por hash del contenido. Las descargas nuevas son las ruedas Python/cu118 y dependencias, directamente en el entorno aislado de C:, sin caché pip.

Si los pesos están en otra carpeta, se puede pasar `-ModelsRoot "RUTA"`; no copia ni mueve pesos.

## Ejecución en PowerShell

Después de actualizar la rama desde el directorio del repositorio, ejecutar una sola línea:

```powershell
Set-Location C:\OPENMONTAGE-IA; git pull --ff-only origin feat/local-agent-research-foundation; if ($LASTEXITCODE -eq 0) { & powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup_musetalk_cuda_windows.ps1 } else { throw 'git pull falló; instalador no ejecutado' }
```

El proceso registra el resultado en `.runtime\musetalk-cuda-rtx4060\install.log`, `setup-state.json` y `cuda-compatibility-report.json`.

## Qué significa “verificado”

El cierre correcto confirma PyTorch/CUDA en la RTX 4060, importa MuseTalk/MMPose/MMCV y ejecuta una operación pequeña de NMS en la GPU. No carga pesos, no lee videos/audio, no realiza inferencia ni genera clips. El adaptador de MuseTalk selecciona este runtime solo si ambos recibos dicen `ready`/`cuda-smoke-passed`, las versiones y el NMS CUDA coinciden y `nvidia-smi` sigue viendo una RTX 4060. En caso contrario conserva el runtime CPU y el preflight informa el bloqueo. La actualización de código requiere reiniciar Studio para que cargue el adaptador nuevo. Este smoke test no es una inferencia: todavía falta validar el flujo con un video y audio reales antes de declarar completo el lipsync.

## Limitaciones de compatibilidad

MuseTalk upstream recomienda Python >=3.10 y CUDA 11.7. El runtime preparado mantiene la serie PyTorch 2.0.1 que ya usa la preparación CPU del proyecto y emplea la rueda oficial CUDA 11.8, más una rueda MMCV Windows fijada para PyTorch 2.0 / Python 3.11. La compatibilidad CUDA real solo queda confirmada cuando el script pasa su smoke test en esta RTX 4060. No se debe reutilizar este pin para la futura RTX 5060 sin revisar y preparar su propio runtime.
