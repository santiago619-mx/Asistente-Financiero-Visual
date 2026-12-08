# Entrenamiento del modelo

Esta guía explica cómo pasar de fotos etiquetadas a un modelo de TensorFlow.js
que reconozca las 11 denominaciones de la app. El resultado se coloca en
`model/` y la app lo carga sin cambiar el código.

> **Estado de la herramienta.** La TensorFlow Object Detection API (TFOD) es la
> vía recomendada por este proyecto porque produce directamente el contrato
> `detection_boxes` / `detection_scores` / `detection_classes` /
> `num_detections` que consume la app. Google dejó de mantenerla y depende de
> `tf.estimator`, eliminado en TensorFlow 2.16. Por eso se fija TensorFlow
> 2.15.1 y Python 3.10/3.11. Si necesitas una alternativa moderna, consulta la
> sección [Alternativas](#10-alternativas-modernas).

## Qué incluye esta carpeta

```text
training/
├── README.md                         # esta guía
├── Asistente_Financiero_Visual_Entrenamiento.ipynb
├── requirements.txt
├── label_map.pbtxt                   # 11 clases, IDs 1–11
├── dataset/
│   └── README.md                     # estructura, captura y etiquetado
└── scripts/
    ├── classes.py                    # orden de clases compartido
    ├── validate_dataset.py            # revisa XML, cajas, duplicados y balance
    ├── split_dataset.py               # divide raw/ en train/val/test
    ├── prepare_tfrecords.py           # Pascal VOC -> TFRecord TFOD
    ├── configure_pipeline.py          # pipeline.config desde el checkpoint COCO
    ├── evaluate_saved_model.py        # mAP@0.5, precisión, recall, F1
    └── convert_to_tfjs.py             # SavedModel -> TFJS + model-config.json
```

## Requisitos

| Componente | Versión | Nota |
| --- | --- | --- |
| Python | 3.10 o 3.11 | TF 2.15 no publica ruedas para 3.12+. |
| TensorFlow | 2.15.1 | Última versión con `tf.estimator`. |
| TensorFlow.js | 4.22.0 | Igual que `vendor/tf.min.js`. |
| GPU | Opcional | Una T4 de Colab basta para 5,000–20,000 pasos. |
| RAM | 12 GB+ | El dataset se puede generar por partes. |

En Colab, si el entorno actual usa Python 3.12 o superior, abre
**Tools → Command Palette → Use fallback runtime version** y vuelve a conectar.
Si esa opción ya no existe, usa un contenedor local
`tensorflow/tensorflow:2.15.1-gpu-jupyter` o un entorno Conda con Python 3.11.

## 1. Prepara el dataset

Sigue [`dataset/README.md`](dataset/README.md). En resumen:

1. Captura fotos propias o usa una fuente con licencia compatible.
2. Etiqueta con LabelImg en formato Pascal VOC.
3. Usa exactamente los nombres de `label_map.pbtxt`.
4. Separa por sesión de captura, no por fotograma.
5. Verifica:

```powershell
python training/scripts/validate_dataset.py `
  --root training/dataset `
  --strict `
  --json-out training/dataset/report.json
```

El comando falla si hay XML huérfanos, clases desconocidas, cajas fuera de la
imagen o duplicados exactos. Las advertencias de balance no siempre deben
bloquearte, pero un ratio mayor a 8× es una señal de alarma.

Si tienes las fotos en `dataset/raw/images` y los XML en
`dataset/raw/annotations`:

```powershell
python training/scripts/split_dataset.py `
  --images training/dataset/raw/images `
  --annotations training/dataset/raw/annotations `
  --output training/dataset
```

La división es estratificada por clase y reproducible con `--seed 42`.
Después vuelve a ejecutar `validate_dataset.py` sobre la carpeta dividida.

### Reglas de etiquetado que más afectan la precisión

- Una caja por pieza, ajustada al objeto completo.
- Anverso y reverso comparten la misma clase.
- No anotes texto, números de serie ni el escudo por separado.
- Las monedas se anotan con caja cuadrada; los billetes con rectángulo alineado
  a los ejes, aunque estén rotados.
- Los negativos (manos, mesa, otras monedas) se dejan sin objetos.
- Si una pieza está cortada por el borde, descarta la foto.

## 2. Genera los TFRecords

```powershell
python training/scripts/prepare_tfrecords.py `
  --root training/dataset `
  --label-map training/label_map.pbtxt
```

Salida:

```text
training/dataset/tfrecords/train.record
training/dataset/tfrecords/val.record
training/dataset/tfrecords/test.record   # si existe el split
```

El script valida las cajas y escribe las claves que espera TFOD:
`image/encoded`, `image/width`, `image/height`, `image/object/bbox/*`,
`image/object/class/text` y `image/object/class/label`.

## 3. Instala TFOD API

### Opción A: Colab (recomendada)

Abre [`Asistente_Financiero_Visual_Entrenamiento.ipynb`](Asistente_Financiero_Visual_Entrenamiento.ipynb)
en Colab y ejecuta las celdas en orden. El notebook:

1. comprueba GPU y versión de Python;
2. instala TensorFlow 2.15.1, TensorFlow.js y la API TFOD;
3. monta Google Drive y valida el dataset;
4. descarga el checkpoint COCO de SSD MobileNetV2 FPNLite 320;
5. genera los TFRecords y edita la pipeline;
6. entrena con `model_main_tf2.py`;
7. evalúa con `evaluate_saved_model.py`;
8. exporta el SavedModel y lo convierte a TFJS;
9. copia `model.json`, los shards y `model-config.json` al proyecto.

### Opción B: Windows local

Requisitos: Git, Python 3.11, Visual C++ Build Tools y `protoc` (por ejemplo
`choco install protoc`). En PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r training\requirements.txt

git clone --depth 1 https://github.com/tensorflow/models.git vendor\tf-models
Set-Location vendor\tf-models\research
protoc object_detection\protos\*.proto --python_out=.
Copy-Item object_detection\packages\tf2\setup.py .
python -m pip install .
python object_detection\builders\model_builder_tf2_test.py
Set-Location ..\..\..
```

Si `protoc` no está en el PATH, descarga `protoc-*.zip` desde
<https://github.com/protocolbuffers/protobuf/releases>, descomprime y agrega
`bin\protoc.exe` al PATH. La prueba `model_builder_tf2_test.py` debe terminar
con `OK`; si falla, revisa que TensorFlow sea 2.15.1 y que hayas compilado los
protos.

> No instales `tensorflow` sin fijar la versión: pip podría subir a 2.16+ y
> romper TFOD con `ModuleNotFoundError: No module named 'tensorflow.python.estimator'`.

## 4. Descarga el checkpoint base

Se parte de SSD MobileNetV2 FPNLite 320 entrenado en COCO. Es pequeño, rápido en
WebGL y suficientemente preciso para 11 clases.

```powershell
New-Item -ItemType Directory -Force training\pretrained | Out-Null
Invoke-WebRequest `
  -Uri http://download.tensorflow.org/models/object_detection/tf2/20200711/ssd_mobilenet_v2_fpnlite_320x320_coco17_tpu-8.tar.gz `
  -OutFile training\pretrained\ssd_mobilenet_v2_fpnlite_320.tar.gz
tar -xzf training\pretrained\ssd_mobilenet_v2_fpnlite_320.tar.gz -C training\pretrained
```

Quedará:

```text
training/pretrained/ssd_mobilenet_v2_fpnlite_320x320_coco17_tpu-8/
├── checkpoint/
│   ├── ckpt-0.data-00000-of-00001
│   ├── ckpt-0.index
│   └── ...
├── pipeline.config
└── saved_model/
```

No copies el `saved_model` de COCO al proyecto: tiene 90 clases. Primero hay que
afinar el checkpoint con tus 11 clases.

## 5. Configura la pipeline

Copia `pipeline.config` y edita estos campos. El notebook lo hace con
`object_detection.utils.config_util`, que es más seguro que editar texto a mano.

```textproto
model {
  ssd {
    num_classes: 11
    image_resizer {
      fixed_shape_resizer {
        height: 320
        width: 320
      }
    }
    ...
  }
}

train_config {
  batch_size: 16
  fine_tune_checkpoint: "training/pretrained/ssd_mobilenet_v2_fpnlite_320x320_coco17_tpu-8/checkpoint/ckpt-0"
  fine_tune_checkpoint_type: "detection"
  fine_tune_checkpoint_version: V2
  num_steps: 20000
  optimizer {
    momentum_optimizer {
      learning_rate {
        cosine_decay_learning_rate {
          learning_rate_base: 0.02
          total_steps: 20000
          warmup_learning_rate: 0.001
          warmup_steps: 1000
        }
      }
      momentum_optimizer_value: 0.9
    }
  }
  data_augmentation_options { random_horizontal_flip { } }
  data_augmentation_options { random_adjust_brightness { max_delta: 0.2 } }
  data_augmentation_options { random_adjust_contrast { min_delta: 0.8 max_delta: 1.2 } }
  data_augmentation_options { random_jpeg_quality { min_jpeg_quality: 70 max_jpeg_quality: 95 } }
}

train_input_reader {
  label_map_path: "training/label_map.pbtxt"
  tf_record_input_reader { input_path: "training/dataset/tfrecords/train.record" }
}

eval_config {
  metrics_set: "coco_detection_metrics"
  use_moving_averages: false
}

eval_input_reader {
  label_map_path: "training/label_map.pbtxt"
  shuffle: false
  num_epochs: 1
  tf_record_input_reader { input_path: "training/dataset/tfrecords/val.record" }
}
```

Notas:

- `batch_size: 16` funciona en una T4 de 16 GB. Si hay OOM, baja a 8 y reduce
  `learning_rate_base` a 0.01.
- `num_steps: 20000` suele bastar con 3,000–6,000 imágenes. Con menos datos,
  vigila sobreajuste en TensorBoard.
- `fine_tune_checkpoint_type: "detection"` reutiliza el detector COCO, no solo
  el clasificador. Es lo que permite aprender cajas con pocos datos.
- No cambies el orden de las clases sin volver a generar el label map y los
  TFRecords.

## 6. Entrena

Desde la raíz del proyecto, con el entorno activo y `vendor/tf-models/research`
en `PYTHONPATH`:

```powershell
$env:PYTHONPATH = "$PWD\vendor\tf-models\research"
python vendor\tf-models\research\object_detection\model_main_tf2.py `
  --model_dir=training\model `
  --pipeline_config_path=training\pipeline.config `
  --alsologtostderr
```

En otra terminal, para ver métricas en vivo:

```powershell
tensorboard --logdir training\model --port 6006
```

Abre <http://localhost:6006>. Revisa:

- `Loss/classification_loss` y `Loss/localization_loss`: deben bajar y
  estabilizarse, no oscilar sin control.
- `DetectionBoxes_Precision/mAP`: métrica principal.
- `DetectionBoxes_Recall/AR@100`: útil cuando hay muchas piezas pequeñas.
- Curvas por clase en `DetectionBoxes_Precision/mAP@.50IOU` si están disponibles.

Detén cuando `mAP@0.5` de validación se estanque durante 2,000–3,000 pasos.
No elijas el checkpoint por el loss de entrenamiento.

### Evaluación independiente

El script incluido calcula AP por clase, mAP@0.5 y precisión/recall con el
umbral de la app:

```powershell
python training\scripts\evaluate_saved_model.py `
  --saved-model training\exported_model\saved_model `
  --root training\dataset `
  --split val `
  --out training\eval
```

Salida: `training/eval/metrics.json`, `detections.csv` y una tabla por clase.

Métricas objetivo para este proyecto:

| Métrica | Prototipo | Producción |
| --- | --- | --- |
| mAP@0.5 | ≥ 0.70 | ≥ 0.85 |
| AP por clase | ≥ 0.55 | ≥ 0.70 |
| Precision @ 0.55 | ≥ 0.85 | ≥ 0.92 |
| Recall @ 0.55 | ≥ 0.75 | ≥ 0.85 |
| Latencia p95, teléfono medio | ≤ 500 ms | ≤ 300 ms |
| FPS de inferencia | ≥ 6 | ≥ 10 |
| Falsos anuncios por 5 min | ≤ 2 | ≤ 1 |

La app prioriza no anunciar mal. Si hay conflicto entre precisión y recall,
sube el umbral de confianza o la estabilización antes de bajar la calidad del
modelo.

## 7. Exporta el SavedModel

```powershell
python vendor\tf-models\research\object_detection\exporter_main_v2.py `
  --input_type=image_tensor `
  --pipeline_config_path=training\pipeline.config `
  --trained_checkpoint_dir=training\model `
  --output_directory=training\exported_model
```

El resultado es `training/exported_model/saved_model/`. Verifica que la firma
`serving_default` tenga las cuatro salidas TFOD. Si no, el conversor y la app
pueden inferirlas por forma, pero es mejor declararlas.

## 8. Convierte a TensorFlow.js

```powershell
python training\scripts\convert_to_tfjs.py `
  --saved-model training\exported_model\saved_model `
  --output model `
  --model-config model\model-config.json `
  --force
```

El script:

1. inspecciona la firma `serving_default`;
2. ejecuta `tensorflowjs_converter --input_format=tf_saved_model
   --output_format=tfjs_graph_model`;
3. comprueba que `model.json` y todos los `.bin` existan;
4. escribe `model-config.json` con el tamaño de entrada, dtype y nombres de
   salida reales.

También puedes ejecutar el conversor a mano:

```powershell
tensorflowjs_converter `
  --input_format=tf_saved_model `
  --output_format=tfjs_graph_model `
  --saved_model_tags=serve `
  --signature_name=serving_default `
  training\exported_model\saved_model `
  model
```

### Contrato que debe cumplir el modelo

```text
entrada:  [1, 320, 320, 3]  uint8 o float32
salidas:  detection_boxes    [1, N, 4]  [y1, x1, y2, x2] normalizado
          detection_scores   [1, N]
          detection_classes  [1, N]       IDs 1–11
          num_detections     [1] o escalar
```

La app aplica `classIdOffset: 1` (clase 0 = fondo). Si tu exportación usa IDs
0–10, cambia `classIdOffset` a 0 en `model/model-config.json`.

La app también admite una única salida `[1, N, 6]` con filas
`[y1, x1, y2, x2, score, class]`; en ese caso usa `format: "tensor"` y
`singleTensor`. Para este pipeline no es necesario.

### Cuantización

`--quantize uint8` reduce el tamaño y acelera la carga, pero puede bajar el
mAP. Úsala solo después de medir el modelo sin cuantizar. `--quantize float16`
es un compromiso habitual. Vuelve a ejecutar `evaluate_saved_model.py` sobre el
modelo convertido o prueba la app con el mismo split.

## 9. Integra y verifica en la app

1. Copia `model.json`, `group*.bin` y `model-config.json` a `model/`.
2. Sirve la app por HTTP: `python -m http.server 8000 --bind 127.0.0.1`.
3. Abre `http://127.0.0.1:8000`.
4. El estado **Modelo** debe mostrar `Listo` y el backend (`webgl` o `cpu`).
5. Prueba con cada denominación, ambas caras y las condiciones de
   [`../TESTING.md`](../TESTING.md).
6. Si cambiaste archivos publicados, incrementa `CACHE_VERSION` en
   `service-worker.js` y vuelve a desplegar.

Si el modelo carga pero no detecta nada:

- compara `input.type` y `input.normalize` con la firma real;
- revisa `outputs` en `model-config.json`;
- confirma `classIdOffset` y el orden de `labels`;
- baja temporalmente `minScore` a 0.1 para ver si hay cajas;
- abre la consola y revisa los nombres de salida que reporta `ModelDetector`.

## 10. Alternativas modernas

TFOD API sigue siendo la ruta más directa para el contrato de esta app, pero no
es la única:

- **TF-Vision / Model Garden**: mantiene detección con SSD y EfficientDet.
  Exporta SavedModel, pero el pipeline de datos es más complejo.
- **MediaPipe Model Maker / LiteRT**: excelente para TFLite en Android, no para
  TensorFlow.js en web.
- **YOLO (Ultralytics)**: rápido de entrenar y exportar, pero su salida es un
  tensor único con otra semántica. La app tendría que adaptar el parseo y el
  NMS; no es el camino incluido aquí.

Si migras a otra arquitectura, conserva el contrato de salida o añade un
adaptador en `js/detector.js`. No cambies el orden de clases sin actualizar
`js/config.js`, `label_map.pbtxt` y `model-config.json`.

## 11. Datasets públicos y licencias

No existe un dataset oficial de billetes mexicanos con licencia clara para
entrenamiento comercial. Opciones responsables:

1. **Fotos propias con consentimiento.** Es la opción con menos riesgo legal y
   la que mejor refleja tu cámara, iluminación y fondo.
2. **Roboflow Universe.** Busca “Mexican banknotes”, “billetes mexicanos”,
   “Mexican coins”. Revisa la licencia de cada proyecto; muchas son CC BY 4.0,
   pero otras prohíben uso comercial. Exporta en Pascal VOC o COCO y convierte
   las anotaciones.
3. **Kaggle.** Busca “Mexican banknotes” y “Mexican coins”. Verifica la licencia
   en la página del dataset y si las imágenes incluyen personas, números de
   serie o marcas de agua.
4. **Open Images / COCO como negativos.** Sirven para enseñar al modelo a no
   confundir manos, escritorios, tarjetas o monedas de otros países. No aportan
   las denominaciones mexicanas.
5. **Catálogo del Banco de México.** Las imágenes oficiales de billetes y
   monedas en circulación son una referencia visual excelente, pero **no** son
   un dataset de entrenamiento con licencia abierta. No las descargues en masa
   ni las redistribuyas sin revisar los términos.

Checklist de licencia:

- [ ] La licencia permite entrenar y usar el modelo con fines académicos o
      comerciales, según tu caso.
- [ ] La licencia permite redistribuir el modelo entrenado, no solo las fotos.
- [ ] No hay caras, placas, documentos ni datos personales.
- [ ] No hay números de serie legibles ni imágenes que puedan facilitar fraude.
- [ ] Guardaste atribución y versión del dataset.
- [ ] Separaste train/val/test por fuente y por sesión.

Los billetes y monedas son objetos regulados. No reproduzcas billetes para
entregarlos como si fueran reales, no los imprimas en alta calidad y no uses la
app para certificar autenticidad. Es una ayuda de accesibilidad, no un
verificador forense.

## 12. Problemas frecuentes

| Síntoma | Causa probable | Solución |
| --- | --- | --- |
| `No module named 'tensorflow.python.estimator'` | TF 2.16+ | Vuelve a TF 2.15.1. |
| `No module named 'object_detection'` | API no instalada o `PYTHONPATH` incorrecto | Repite la instalación y exporta `PYTHONPATH`. |
| `protoc: command not found` | Falta protoc | Instálalo o agrega `bin` al PATH. |
| OOM en Colab | Batch grande o imágenes grandes | `batch_size: 8`, 320×320, cierra otras sesiones. |
| mAP se queda en 0 | Label map, IDs o TFRecords mal | Revisa `validate_dataset.py` y el orden de clases. |
| mAP sube y cae | Learning rate alto o dataset sucio | Baja LR, limpia duplicados, más datos. |
| El modelo carga pero no detecta | dtype, normalización u outputs | Ajusta `model-config.json`; revisa la consola. |
| Detecta la clase equivocada | Orden de labels distinto | Reentrena o corrige `labels` y `classIdOffset`. |
| La PWA sigue con el modelo viejo | Caché del service worker | Incrementa `CACHE_VERSION` y actualiza. |
| El modelo pesa mucho | Backbone grande o sin cuantizar | SSD 320, poda, cuantización uint8/float16. |

## 13. Seguridad y ética

- Pide consentimiento escrito antes de fotografiar a una persona.
- No publiques el dataset con caras, voces, ubicaciones o números de serie.
- No uses la app para autenticar billetes ni para decisiones financieras.
- Prueba con acompañante y en un lugar privado si manipulas efectivo.
- Reporta falsos positivos y falsos negativos; en accesibilidad, un anuncio
  equivocado puede hacer que alguien entregue o reciba el cambio incorrecto.
- Documenta la versión del modelo, el dataset y la fecha de evaluación.

Plantilla de consentimiento y protocolo de pruebas:
[`../TESTING.md`](../TESTING.md).
