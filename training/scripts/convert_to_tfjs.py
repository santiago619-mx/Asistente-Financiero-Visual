#!/usr/bin/env python3
"""Convierte un SavedModel TFOD a TensorFlow.js GraphModel y genera model-config.json.

Uso:
  python training/scripts/convert_to_tfjs.py \
      --saved-model training/exported_model/saved_model \
      --output model \
      --model-config model/model-config.json

Requiere tensorflow y tensorflowjs. El comando tensorflowjs_converter debe
estar en el PATH (se instala con tensorflowjs).

El script inspecciona la firma serving_default para escribir nombres de salida
reales. Si el conversor expone nombres internos, la app también puede inferir
las salidas por forma, pero es preferible declararlas aquí.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

try:
    import tensorflow as tf
except ImportError:
    print(
        "ERROR: falta TensorFlow. Instala TensorFlow 2.15 en un entorno Python "
        "3.10/3.11 con: pip install -r training/requirements.txt",
        file=sys.stderr,
    )
    raise SystemExit(2)

from classes import CLASS_ORDER


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saved-model", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("model"))
    parser.add_argument("--model-config", type=Path, default=Path("model/model-config.json"))
    parser.add_argument("--model-path", default="./model/model.json",
                        help="Ruta que la app usará en model-config.json.")
    parser.add_argument("--signature", default="serving_default")
    parser.add_argument("--size", type=int, default=320)
    parser.add_argument("--quantize", choices=["none", "uint8", "float16"], default="none")
    parser.add_argument("--skip-op-check", action="store_true",
                        help="Permite convertir grafos con ops que TFJS valida pero no ejecuta.")
    parser.add_argument("--force", action="store_true", help="Borra el contenido previo de --output.")
    return parser.parse_args()


def compact(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower().replace(":", ""))


def clean_tfjs_name(name: str) -> str:
    return re.sub(r":\d+$", "", str(name))


def resolve_tfjs_output_names(model_json: dict, semantic: dict[str, str]) -> dict[str, str]:
    """Lee los nombres reales del GraphModel TFJS.

    `tensorflowjs_converter` conserva algunas claves de la firma, pero renombra
    otras a Identity/Identity_1/... y la app recibe los nombres del grafo. Se
    usan las formas para identificar cajas y contador; las dos salidas [1, N]
    restantes siguen el orden de la firma envuelta: clases y luego scores.
    """
    signature = model_json.get("signature") or {}
    raw = signature.get("outputs") or {}
    entries = []
    for key, info in raw.items():
        name = clean_tfjs_name(info.get("name") or key)
        dims = []
        for dim in (info.get("tensorShape") or {}).get("dim", []):
            try:
                dims.append(int(dim.get("size")))
            except (TypeError, ValueError):
                dims.append(-1)
        entries.append({"name": name, "dims": dims, "compact": compact(name)})

    if not entries:
        return semantic

    used = set()

    def exact_or_shape(wanted: str, predicate) -> str | None:
        target = compact(wanted)
        for entry in entries:
            if entry["name"] in used:
                continue
            if entry["compact"] == target:
                used.add(entry["name"])
                return entry["name"]
        for entry in entries:
            if entry["name"] in used:
                continue
            if predicate(entry["dims"]):
                used.add(entry["name"])
                return entry["name"]
        return None

    boxes = exact_or_shape(
        semantic.get("boxes", "detection_boxes"),
        lambda dims: len(dims) == 3 and dims[-1] == 4,
    )
    count = exact_or_shape(
        semantic.get("count", "num_detections"),
        lambda dims: len(dims) <= 1,
    )

    rank2 = [
        entry for entry in entries
        if entry["name"] not in used
        and len(entry["dims"]) == 2
        and not re.search(r"raw|anchor|proposal|multiclass", entry["compact"])
    ]
    classes = exact_or_shape(
        semantic.get("classes", "detection_classes"),
        lambda dims: False,
    )
    if classes is None and rank2:
        classes = rank2.pop(0)["name"]
        used.add(classes)
    scores = exact_or_shape(
        semantic.get("scores", "detection_scores"),
        lambda dims: False,
    )
    if scores is None and rank2:
        scores = rank2.pop(0)["name"]
        used.add(scores)

    return {
        "boxes": boxes or semantic.get("boxes", "detection_boxes"),
        "scores": scores or semantic.get("scores", "detection_scores"),
        "classes": classes or semantic.get("classes", "detection_classes"),
        "count": count or semantic.get("count", "num_detections"),
    }


def resolve_output_names(outputs: dict) -> dict[str, str]:
    entries = list(outputs.keys())

    def take(wanted: str, exclude: str | None = None) -> str | None:
        target = compact(wanted)
        best = None
        best_score = 0
        for name in entries:
            key = compact(name)
            if exclude and re.search(exclude, key):
                continue
            score = 0
            if key == target:
                score = 100
            elif key.startswith(target):
                score = 80
            elif key.endswith(target):
                score = 70
            elif target in key:
                score = 60
            if score > best_score:
                best = name
                best_score = score
        return best

    boxes = take("detection_boxes", r"raw|anchor|proposal|keypoint|mask|multiclass")
    scores = take("detection_scores", r"raw|anchor|proposal|keypoint|mask|multiclass")
    classes = take("detection_classes")
    count = take("num_detections") or take("detection_count")

    if boxes is None:
        for name, spec in outputs.items():
            shape = list(spec.shape)
            if len(shape) == 3 and shape[-1] == 4 and not re.search(r"raw|anchor", compact(name)):
                boxes = name
                break
    if boxes is None:
        for name, spec in outputs.items():
            shape = list(spec.shape)
            if len(shape) == 3 and shape[-1] == 4:
                boxes = name
                break
    if count is None:
        for name, spec in outputs.items():
            shape = list(spec.shape)
            if len(shape) <= 1:
                count = name
                break

    rank2 = [
        name for name, spec in outputs.items()
        if len(list(spec.shape)) == 2 and name not in {boxes, scores, classes, count}
    ]
    if classes is None and rank2:
        classes = rank2.pop(0)
    if scores is None and rank2:
        scores = rank2.pop(0)

    return {
        "boxes": boxes or "detection_boxes",
        "scores": scores or "detection_scores",
        "classes": classes or "detection_classes",
        "count": count or "num_detections",
    }


def main() -> int:
    args = parse_args()
    if not (args.saved_model / "saved_model.pb").exists():
        print(f"ERROR: no existe {args.saved_model / 'saved_model.pb'}", file=sys.stderr)
        return 2

    converter = shutil.which("tensorflowjs_converter")
    if converter is None:
        local = Path(sys.executable).with_name("tensorflowjs_converter.exe")
        if not local.exists():
            local = Path(sys.executable).with_name("tensorflowjs_converter")
        if local.exists():
            converter = str(local)
    if converter is None:
        print(
            "ERROR: no se encontró tensorflowjs_converter. Instala tensorflowjs:\n"
            "  pip install tensorflowjs==4.22.0",
            file=sys.stderr,
        )
        return 2

    args.output.mkdir(parents=True, exist_ok=True)
    if any(args.output.iterdir()) and not args.force:
        print(f"ERROR: {args.output} no está vacío. Usa --force para reemplazarlo.", file=sys.stderr)
        return 2
    if args.force:
        for item in args.output.iterdir():
            if item.is_dir():
                shutil.rmtree(item)
            else:
                item.unlink()

    print(f"Inspeccionando firma {args.signature}…")
    loaded = tf.saved_model.load(str(args.saved_model))
    signature = loaded.signatures.get(args.signature)
    if signature is None:
        print(f"ERROR: no existe la firma {args.signature}.", file=sys.stderr)
        return 2

    input_specs = signature.structured_input_signature[1]
    input_name, input_spec = next(iter(input_specs.items()))
    input_shape = list(input_spec.shape)
    height = input_shape[1] if len(input_shape) > 2 and input_shape[1] else args.size
    width = input_shape[2] if len(input_shape) > 2 and input_shape[2] else args.size
    input_dtype = input_spec.dtype.name
    # TensorFlow.js no tiene dtype uint8: el convertidor expone la entrada como
    # int32. La app debe preparar el tensor con ese mismo dtype.
    input_type = "int32" if input_dtype in {"uint8", "int32"} else "float32"

    outputs = resolve_output_names(signature.structured_outputs)
    print("Entrada:", input_name, input_shape, input_dtype)
    print("Salidas detectadas:", outputs)

    command = [
        converter,
        "--input_format=tf_saved_model",
        "--output_format=tfjs_graph_model",
        "--saved_model_tags=serve",
        f"--signature_name={args.signature}",
    ]
    if args.quantize == "uint8":
        command.append("--quantize_uint8")
    elif args.quantize == "float16":
        command.append("--quantize_float16")
    if args.skip_op_check:
        command.append("--skip_op_check")
    command.extend([str(args.saved_model), str(args.output)])

    print("Ejecutando:", " ".join(command))
    result = subprocess.run(command, check=False)
    if result.returncode != 0:
        print("ERROR: tensorflowjs_converter falló.", file=sys.stderr)
        return result.returncode

    model_json = args.output / "model.json"
    if not model_json.exists():
        print(f"ERROR: no se generó {model_json}", file=sys.stderr)
        return 1

    # Verifica que model.json sea JSON válido y que los shards existan.
    data = json.loads(model_json.read_text(encoding="utf-8"))
    outputs = resolve_tfjs_output_names(data, outputs)
    print("Salidas TFJS reales:", outputs)
    shard_names = {
        item
        for group in data.get("weightsManifest", [])
        for item in group.get("paths", [])
    }
    missing = [name for name in shard_names if not (args.output / name).exists()]
    if missing:
        print(f"ERROR: faltan shards referenciados por model.json: {missing[:5]}", file=sys.stderr)
        return 1

    model_path = args.model_path
    if not model_path:
        model_path = "./model/model.json"
        try:
            relative = Path(os.path.relpath(args.output.resolve(), Path.cwd().resolve()))
            if ".." not in relative.parts:
                model_path = f"./{relative.as_posix().strip('/')}/model.json"
        except ValueError:
            pass

    config = {
        "modelPath": model_path,
        "format": "tfod",
        "input": {
            "width": int(width),
            "height": int(height),
            "type": input_type,
            "normalize": "none" if input_type != "float32" else "0-1",
        },
        "outputs": outputs,
        "labels": list(CLASS_ORDER),
        "classIdOffset": 1,
        "minScore": 0.2,
        "maxDetections": 25,
        "nmsIou": 0.45,
    }

    args.model_config.parent.mkdir(parents=True, exist_ok=True)
    args.model_config.write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    generated = args.output / "model-config.generated.json"
    generated.write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    total_bytes = sum(path.stat().st_size for path in args.output.glob("*.bin"))
    print(f"\nModelo TFJS listo en {args.output}")
    print(f"Shards: {len(shard_names)} | Peso total: {total_bytes / (1024 * 1024):.1f} MB")
    print(f"Configuración escrita en {args.model_config}")
    print("\nSiguiente paso: revisa model-config.json y sirve la app por HTTP.")
    print("Si usas cuantización, valida mAP otra vez; puede bajar la precisión.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
