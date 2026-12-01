# LongCat Avatar 1.6: descarga y bloqueo de compatibilidad

Actualizado: 30 nov 2026. Rama: `feat/local-agent-research-foundation`.

## Candidato recomendado

Para una persona hablando, el candidato actual es **LongCat-Video-Avatar 1.6**: el proyecto oficial lo describe como una actualización con movimientos de boca más naturales y menos deriva en videos largos. Licencia declarada para los pesos: MIT.

- Modelo oficial: https://huggingface.co/meituan-longcat/LongCat-Video-Avatar-1.6
- Código oficial: https://github.com/meituan-longcat/LongCat-Video
- Destino reservado para cualquier descarga nueva: `C:\OPENMONTAGE-IA\DESCARGAS_MODELOS\meituan-longcat--LongCat-Video-Avatar-1.6\`
- Tamaño completo publicado en Hugging Face: **77.6 GB**.
- Componentes mostrados por el repositorio: `base_model` 31.7 GB, `base_model_int8` 15.9 GB, `loraB` 2.52 GB, `whisper-large-v3` 24.7 GB, además de `loraA`, scheduler, separador vocal y metadatos.

## No iniciar todavía esa descarga

La PC objetivo descrita es Ryzen 9 7900X, 32 GB RAM y RTX 5060. La receta oficial de Avatar 1.6 ejecuta `torchrun --nproc_per_node=2` y `--context_parallel_size=2`; no documenta en esa receta el uso con una sola GPU RTX 5060. La carpeta INT8 ocupa 15.9 GB en disco y eso no es el requisito de VRAM. Aún no hay validación de memoria/compatibilidad para la PC objetivo y tampoco un dato actual de espacio libre en C:.

Por tanto, descargar ahora 77.6 GB podría dejar un paquete que no se puede ejecutar. Primero hay que inspeccionar la PC objetivo y confirmar un método de inferencia compatible con su GPU. No se ha descargado, movido ni eliminado ningún archivo.

## Estado de las copias LongCat 1.0 existentes

El inventario con hashes ya registrado fija la revisión del paquete anterior `e25e0323d9956e1b03f033828314e7a9214d8fcb`:

- Avatar Single: **0 de 6 fragmentos coinciden** con la variante Single oficial.
- Avatar Multi: **5 de 6** coinciden; el fragmento 1 no coincide.
- Modelo base `LongCat-Video` en F:: sus seis fragmentos fueron verificados previamente.
- Los archivos con contenido distinto se conservan; no se describen como corruptos ni se sobrescriben.

No descargues esos shards v1.0 como paso siguiente: v1.6 es el candidato investigado y aún se debe resolver compatibilidad antes de elegir pesos.

## Camino de preparación

1. Mantener la descarga bloqueada hasta inspeccionar RTX 5060 y espacio libre de C: en la PC objetivo.
2. Revisar integración del runtime oficial 1.6, su ruta INT8, consumo real de VRAM y si existe una configuración de una GPU compatible.
3. Si la ruta es viable, generar una lista filtrada y fijada por revisión con archivos obligatorios, tamaños, SHA256 y destino en C:. La descarga completa de 77.6 GB solo se usaría si la ruta necesita todos esos archivos.
4. Adaptar preflight/Studio para exigir evidencias reales de pesos compatibles y reportar “bloqueado” si la GPU o archivos no cumplen.
5. Probar inferencia local de una sola persona con audio y revisar sincronía antes de conectarlo al ensamblado Wan.

## Alternativa de sincronización

MuseTalk se mantiene como alternativa de posproceso para sincronizar un video facial existente con audio. Su entorno actual no es compatible con la GPU Blackwell hasta validar PyTorch/CUDA y dependencias MMLab en la PC objetivo. Wav2Lip oficial no es apto para uso comercial sin licencia adicional, así que no se selecciona para videos monetizados.

## Fuentes primarias

- README oficial y receta de inferencia: https://github.com/meituan-longcat/LongCat-Video
- Pesos, licencia y tamaño: https://huggingface.co/meituan-longcat/LongCat-Video-Avatar-1.6
- Inventario previo LongCat 1.0: [LONGCAT_AVATAR_WAN_PLAN_ES.md](LONGCAT_AVATAR_WAN_PLAN_ES.md)
