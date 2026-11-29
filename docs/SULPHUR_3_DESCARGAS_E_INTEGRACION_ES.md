# Sulphur-3: inventario de descarga y plan de integración

**Estado:** aprobado para evaluación técnica; aún no descargado ni integrado en Studio.  
**Equipo objetivo:** Ryzen 9 7900X, 32 GB RAM, RTX 5060, M.2 de 500 GB.  
**Ubicación de descargas:** mantener todo nuevo en C:, según la regla del proyecto.  
**Fecha de revisión:** 2026-11-29.

## Decisión técnica

Sulphur-3 es un ajuste de MiniMax H3 para generar tomas de video. No sustituye al agente local que interpreta la descripción/transcripción, crea el guion y prepara escenas. Ese agente debe producir un plan editable; Sulphur recibe prompts de escenas ya aprobadas.

WanGP incluye MiniMax H3 y permite definir finetunes/checkpoints propios. La ruta de integración recomendada es probar Sulphur como finetune de H3 en WanGP, sin crear otra instalación de ComfyUI o WanGP. El soporte general de H3/W4A8 en WanGP no demuestra por sí mismo que este checkpoint concreto sea compatible: el smoke test de carga y una toma breve siguen pendientes.

La variante `s3_ref2va` está marcada por el publicador como “not trained”; no prometer generación guiada por referencias con esa variante.

## Descarga requerida para la primera prueba

| Archivo | Tamaño publicado | Uso | Fuente |
|---|---:|---|---|
| `quantized/s3_w4a8.safetensors` | 11.4 GB | Checkpoint Sulphur-3 W4A8 con RL, candidato inicial para WanGP/H3 | [SulphurAI/Sulphur-3](https://huggingface.co/SulphurAI/Sulphur-3/blob/main/quantized/s3_w4a8.safetensors) |
| `text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` | 15.7 GB | Codificador de texto H3 cuantizado; solo si el inventario local no tiene un encoder H3 compatible | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3/blob/main/text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors) |
| `vae/minimax_h3_video_vae_fp16.safetensors` | 5.21 GB | VAE de video H3; solo si falta el compatible en el runtime | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3/blob/main/vae/minimax_h3_video_vae_fp16.safetensors) |
| `vae/minimax_h3_audio_vae_fp32.safetensors` | 605 MB | VAE de audio H3; solo si falta el compatible y se va a verificar el audio nativo | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3/blob/main/vae/minimax_h3_audio_vae_fp32.safetensors) |
| `LICENSE` | texto pequeño | Registrar y revisar las condiciones aplicables al checkpoint derivado antes de usar o redistribuir | [Licencia de Sulphur-3](https://huggingface.co/SulphurAI/Sulphur-3/blob/main/LICENSE) |

**Huella publicada de `s3_w4a8.safetensors`:** SHA-256 `6c496c746d380bc371e5b9ef0c81cbea4f107e8fba1ac3f6b7d821c4e96e9ae0`. Verificar la descarga contra este valor antes de cargarla.

El total de los cuatro pesos si faltan todos es aproximadamente **32.9 GB**. Es un máximo de referencia, no una orden para bajar duplicados. El encoder y los VAEs pueden ser compartidos con la instalación H3 existente; primero inventariar nombres, tamaños, SHA-256 y compatibilidad. Reservar espacio adicional para caché, temporales y salidas; el disco M.2 de 500 GB no debe llenarse con copias duplicadas.

### Variante elegida

Usar inicialmente `s3_w4a8.safetensors` (variante RL) y no descargar a la vez:

- `s3.safetensors` BF16 (40.2 GB).
- `s3_raw.safetensors` o `s3_raw_w4a8.safetensors` (variantes sin RL).
- `s3_ref2va.safetensors` (marcada “not trained”).
- `s3_corrector.safetensors` (opcional; no requerido para la primera generación).

No mezclar estos archivos ni renombrarlos para simular compatibilidad.

## Componentes que no hay que duplicar

- **WanGP:** comprobar la versión instalada. Si su selector y el finetune manager ya proporcionan H3, reutilizar su runtime y componentes compartidos. Si falta soporte de la variante, agregar un finetune H3 local y verificar el formato W4A8; no cambiar los defaults globales.
- **ComfyUI:** el repositorio ya contiene ComfyUI portable. Sus plantillas nativas MiniMax H3 sirven como referencia del grafo; no son una plantilla Sulphur validada. No instalar una segunda copia de ComfyUI.
- **Agente intérprete:** es una pieza separada. Inventariar el modelo de lenguaje local actual y resolver la disponibilidad de Ollama (#160/#161) antes de descargar otro LLM. El encoder Qwen3-VL de H3 no reemplaza el planificador que debe devolver un storyboard estructurado ni las preguntas contextuales de “Avanzadas”.

## Opcionales, solo después de validar la toma básica

| Archivo | Tamaño | Cuándo usarlo |
|---|---:|---|
| `s3_corrector.safetensors` | 7.99 GB | Solo si una prueba A/B muestra una mejora necesaria y el workflow compatible está identificado |
| `S3_ComfyUI.zip` | 10.6 KB | Solo contiene los nodos/workflow opcionales del corrector; no es necesario para cargar el checkpoint normal |
| VAE de video INT8 ConvRot | variable según revisión publicada | Alternativa para ahorrar memoria si el runtime H3 instalado lo soporta; sustituye al VAE de video estándar, no se instala encima sin validación |

No descargar todavía Turbo LoRA, variantes GGUF de terceros, modelos Ref2VA ni archivos experimentales: no son necesarios para demostrar la ruta base y agregan variables de compatibilidad/licencia.

## Ubicación y ejecución

Mantener la copia canónica bajo `C:\OPENMONTAGE-IA\DESCARGAS_MODELOS\Sulphur-3\` mientras se verifica el inventario y el hash. Después instalarla o enlazarla desde el modelo manager de WanGP, evitando una segunda copia del archivo de 11.4 GB. Las rutas concretas dentro de WanGP/ComfyUI deben salir de la instalación real; no se deben asumir en código ni cambiar los pesos existentes.

## Secuencia de incorporación

1. Confirmar espacio libre en C:, versión de WanGP/ComfyUI, VRAM real de la RTX 5060 y presencia de componentes H3 compatibles. Registrar inventario antes de bajar nada.
2. Obtener consentimiento/licencia aplicable y confirmar que el checkpoint puede usarse dentro de la distribución local del proyecto.
3. Descargar solo los archivos ausentes, a C:, registrar URL, versión/revisión, tamaño y SHA-256. No guardar pesos en Git.
4. Crear un finetune H3 aislado de Sulphur en WanGP; no cambiar el modelo predeterminado del usuario.
5. Ejecutar una toma corta a resolución baja con prompt neutral; comprobar carga, memoria, archivo reproducible y audio. Esta prueba queda pendiente y requiere acceso al equipo objetivo.
6. Comparar calidad contra H3 base usando mismo prompt/semilla cuando sea posible. Mantener Sulphur opcional salvo mejora comprobada.
7. Conectar solo después el planificador: texto/transcripción → análisis local → storyboard editable → preguntas avanzadas por ambigüedades reales → prompts de escena → generación por toma → revisión y montaje.
8. Registrar mediciones y bloqueos en GitHub. No declarar soporte funcional antes de completar estos pasos.

## Licencia y límites

El modelo declara la MiniMax H3 Community License; no es una licencia OSI estándar. La licencia excluye EE. UU., UE, Reino Unido y Corea del Sur; contiene condiciones de uso/redistribución y restricciones para productos comerciales y servicios alojados. La aplicación debe conservar atribuciones y avisos requeridos, entregar los términos pertinentes si distribuye el modelo y no usar outputs para entrenar otro modelo no-H3. Revisar el texto vigente de la licencia antes de empaquetar/distribuir; las reglas de generación no sustituyen los derechos de autor, imagen o datos clínicos.

El H3 base publica clips de 4–15 s y audio estéreo; eso no confirma por sí solo que cada ajuste Sulphur conserve todas las capacidades. Confirmar duración, audio, adherencia y consistencia en el checkpoint real. Sulphur-3 genera tomas; OPENMONTAGE debe planificar y montar el video completo.

## Fuentes técnicas

- [Modelo y archivos Sulphur-3](https://huggingface.co/SulphurAI/Sulphur-3)
- [Checkpoint W4A8 y SHA-256](https://huggingface.co/SulphurAI/Sulphur-3/blob/main/quantized/s3_w4a8.safetensors)
- [Paquete de modelos H3 para ComfyUI](https://huggingface.co/Comfy-Org/MiniMax-H3)
- [Guía de finetunes WanGP](https://github.com/deepbeepmeep/WanGP/blob/main/docs/FINETUNES.md)
- [Licencia H3](https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/LICENSE)
