# Reparar LongCat Avatar Single v1.0

Actualizado: 30 nov 2026. La revisión fijada es `e25e0323d9956e1b03f033828314e7a9214d8fcb`.

## Resultado del inventario de contenido

Las seis rutas actuales bajo `avatar_single` no contienen los seis fragmentos oficiales Single:

- Los archivos 2–6 tienen los mismos SHA256 que los fragmentos **Multi** 2–6, cuyos originales válidos ya están en `avatar_multi`.
- El archivo 1 no coincide con el SHA256 oficial Single 1 ni Multi 1.
- Por lo tanto, **faltan los seis contenidos Single**. Los cinco contenidos Multi válidos no se mueven ni se vuelven a descargar.
- `avatar_single/config.json`, su índice Diffusers y el codificador auxiliar chino están identificados como ya presentes en F: y verificados en el inventario previo.

El usuario confirmó que las direcciones de Single anteriores las recibió de OpenMontage/Codex. No se atribuye la causa al usuario: falta evidencia de por qué los contenidos guardados terminaron clasificados como Multi.

## Descarga requerida

Descargar solo los seis archivos de esta lista, en la revisión fijada. No descargar Multi ni el paquete LongCat Avatar 1.6 como parte de esta reparación.

Destino temporal separado en C: (no sobrescribe los archivos existentes):

`C:\OPENMONTAGE-IA\DESCARGAS_MODELOS\LongCat-Avatar-Single-v1.0-VERIFICAR\avatar_single\`

| Archivo | Bytes | Enlace oficial fijado |
|---|---:|---|
| `diffusion_pytorch_model-00001-of-00006.safetensors` | 10718471704 | https://huggingface.co/meituan-longcat/LongCat-Video-Avatar/resolve/e25e0323d9956e1b03f033828314e7a9214d8fcb/avatar_single/diffusion_pytorch_model-00001-of-00006.safetensors |
| `diffusion_pytorch_model-00002-of-00006.safetensors` | 10707244312 | https://huggingface.co/meituan-longcat/LongCat-Video-Avatar/resolve/e25e0323d9956e1b03f033828314e7a9214d8fcb/avatar_single/diffusion_pytorch_model-00002-of-00006.safetensors |
| `diffusion_pytorch_model-00003-of-00006.safetensors` | 10640118144 | https://huggingface.co/meituan-longcat/LongCat-Video-Avatar/resolve/e25e0323d9956e1b03f033828314e7a9214d8fcb/avatar_single/diffusion_pytorch_model-00003-of-00006.safetensors |
| `diffusion_pytorch_model-00004-of-00006.safetensors` | 10707244640 | https://huggingface.co/meituan-longcat/LongCat-Video-Avatar/resolve/e25e0323d9956e1b03f033828314e7a9214d8fcb/avatar_single/diffusion_pytorch_model-00004-of-00006.safetensors |
| `diffusion_pytorch_model-00005-of-00006.safetensors` | 10665318256 | https://huggingface.co/meituan-longcat/LongCat-Video-Avatar/resolve/e25e0323d9956e1b03f033828314e7a9214d8fcb/avatar_single/diffusion_pytorch_model-00005-of-00006.safetensors |
| `diffusion_pytorch_model-00006-of-00006.safetensors` | 10048417104 | https://huggingface.co/meituan-longcat/LongCat-Video-Avatar/resolve/e25e0323d9956e1b03f033828314e7a9214d8fcb/avatar_single/diffusion_pytorch_model-00006-of-00006.safetensors |

Total: **63,486,814,160 bytes (63.49 GB)**. Confirmado por el usuario: los seis archivos están en cola para descargarse directamente en el destino F: indicado. No se consultó el estado de la cola ni el espacio libre del volumen.

## Integración después de descargar

No mover nada antes de comprobar tamaño y SHA256 oficial de cada archivo. Después de verificar los seis, sustituir únicamente los seis shards bajo `F:\OPENMONTAJE-IA\DESCARGAS_MODELOS\meituan-longcat--LongCat-Video-Avatar\avatar_single\`. Conservar `config.json`, `diffusion_pytorch_model.safetensors.index.json`, las copias Multi, y cualquier archivo no identificado. La descarga a staging C: respeta la regla de que las descargas nuevas van a C:.

Esta reparación de pesos no demuestra que la RTX 5060 pueda ejecutar LongCat. No se ha afirmado inferencia ni se ha movido ningún archivo físico.
