# Integraciones locales de avatar y sincronización labial

Estado de preparación registrado en la rama `feat/local-agent-research-foundation`.
Los diagnósticos no cargan checkpoints, no encolan ComfyUI y no generan medios.

## MuseTalk: posproceso de video con audio

`musetalk_lip_sync` es una operación distinta a generación de avatar. Recibe un
video existente y audio existente, ejecuta MuseTalk sobre la boca y requiere un
nuevo destino MP4 que no exista. El adaptador usa `.runtime/musetalk/jobs` para
copias temporales con nombres seguros para el upstream, conserva originales y
valida con FFprobe que el MP4 tenga pistas de audio y video antes de publicarlo
en el proyecto. La salida se crea de forma exclusiva y nunca sobrescribe un
archivo existente. No se conecta al workflow Wan automáticamente; el agente debe
invocarlo como etapa de posproceso después de que haya un clip y un audio aprobados.

Rutas preparadas:

- Runtime aislado: `.runtime/musetalk/venv/Scripts/python.exe`.
- Código verificado: `.runtime/musetalk/sources/0a89dec45a01`, revisión
  `0a89dec45a0192b824e3cf4daf96c239440c5ed8`.
- Pesos inventariados: `D:\OPENMONTAJE-IA\DESCARGAS_MODELOS\TMElyralab--MuseTalk`.
- Variante identificada por `musetalkV15/unet.pth` y `musetalkV15/musetalk.json`:
  MuseTalk 1.5 / `v15`.

El preflight local del 30 nov 2026 encuentra todos los archivos requeridos en
MuseTalk, y las rutas guardadas de FFmpeg/FFprobe apuntan a binarios 9.0.2 que
responden a `-version`. El único bloqueo actual de MuseTalk es PyTorch CPU.

En este checkout el runtime tiene PyTorch `2.0.1+cpu`, torchvision
`0.15.2+cpu`, Diffusers `0.30.2`, Transformers `4.39.2`, MMCV `2.0.1`,
MMEngine `0.10.7`, MMDetection `3.1.0` y MMPose `1.1.0`. Por eso el preflight
debe bloquear la ejecución en esta máquina aunque haya GPU NVIDIA: ese Python
no puede usar CUDA. La RTX 4060 Laptop reporta 8188 MiB totales; la cifra libre
es dinámica. El README de MuseTalk reporta una prueba Windows a 4 GB con fp16,
pero no equivale a una inferencia verificada de este runtime.

El código y modelo MuseTalk declaran MIT/uso comercial en su README; Whisper,
VAE, DWPose, S3FD, datos de prueba y dependencias conservan sus licencias
propias. El adaptador no concede derechos sobre medios/personas y no incorpora
datos de prueba upstream.

## LongCat Avatar: generación audio-driven separada

El preflight `longcat_avatar_preflight` es solo diagnóstico. El modelo
inventariado en `F:\OPENMONTAJE-IA\DESCARGAS_MODELOS\meituan-longcat--LongCat-Video-Avatar`
incluye directorios oficiales `avatar_single` y `avatar_multi`, clase
`LongCatVideoAvatarTransformer3DModel`, índices safetensors fragmentados y
encoder Wav2Vec2 chino: corresponde a la familia Avatar v1.0. Los tamaños se
leen desde metadatos de archivos; no se recalculan SHA256.

La plantilla incluida es el canvas de Kijai `ComfyUI-WanVideoWrapper`, fijado
en `a7439db30bed0c5b5fa437d77ae8a7bb220dfd00` y marcada
`requires_api_conversion`. Sus loaders solicitan checkpoints empaquetados como
`LongCat/LongCat-Avatar_bf16.safetensors`, LoRA de destilación, pesos Wav2Vec
para ComfyUI, VAE/encoder Wan y nodos personalizados. Esos archivos no son
intercambiables con los checkpoints Diffusers originales en shards de F:; no
se convierten automáticamente ni se descargan duplicados.

El diagnóstico local actual consulta únicamente `GET /object_info`. El
ComfyUI conectado no ofrece 23 tipos de nodo requeridos por el template, así que el
workflow no se puede convertir/ejecutar desde esta plantilla. No se encola
nada. El preflight informa por separado el adaptador nativo LongCat audio-driven:
en el checkout actual no hay `source_dir` ni `model_dir` guardados, el Python de
Studio no declara los módulos requeridos (`torch`, `diffusers`, `transformers`,
`longcat_video`, `audio_separator`), y falta el modelo base `LongCat-Video`
junto al paquete Avatar. Además, el worker existente rechaza Windows nativo y
requiere Linux/WSL con CUDA/NCCL. La RTX 4060 reporta 8188 MiB totales y 7568 MiB
libres durante esta lectura, pero el requisito VRAM del motor no está validado;
los shards ocupan unos 63.5 GB por variante en disco, lo que no estima VRAM ni
prueba que quepan con offload.

La licencia MIT del repositorio oficial y del model card cubre el código/pesos
de la revisión indicada y excluye derechos de marcas y patentes Meituan; las
licencias de dependencias y medios de entrada siguen aplicando.

## Wav2Lip: restringido por licencia

El inventario actual no encontró `wav2lip.pth` ni `wav2lip_gan.pth`. El wrapper
ya no marca disponible por tener solo una carpeta o un paquete importable:
exige `inference.py` y checkpoints reales. Cada ejecución exige declarar
explícitamente uso personal/investigación no comercial o comercial. Comercial
falla cerrado salvo documento y atestación administrativa
`WAV2LIP_COMMERCIAL_LICENSE_PATH` / `WAV2LIP_COMMERCIAL_LICENSE_REVIEWED=1`.
La atestación no verifica semánticamente un contrato y no sustituye la revisión
legal. La versión abierta oficial limita uso a personal/investigación/no
comercial; no habilitar para videos monetizados sin licencia comercial válida.

## Verificación pendiente

Las pruebas automatizadas verifican contratos, clasificación de variantes,
preflight y bloqueo de licencia con fixtures pequeños. No ejecutan inferencia,
no cargan pesos, no envían prompts y no validan calidad ni sincronía audiovisual
real. MuseTalk requiere un runtime CUDA compatible aislado; LongCat requiere
nodos y pesos compatibles con la plantilla o una preparación validada de su
motor original. El issue #189 permanece abierto hasta una prueba local real.

Fuentes oficiales consultadas:

- MuseTalk README y licencia: <https://github.com/TMElyralab/MuseTalk>
- LongCat-Video README: <https://github.com/meituan-longcat/LongCat-Video>
- LongCat Avatar model card/licencia: <https://huggingface.co/meituan-longcat/LongCat-Video-Avatar>
- Wav2Lip README/uso permitido: <https://github.com/Rudrabha/Wav2Lip>
