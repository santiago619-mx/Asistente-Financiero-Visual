#!/usr/bin/env python3
"""Evalúa un SavedModel de TFOD sobre el split de validación.

Calcula AP@0.5 por clase, mAP@0.5 y precisión/recall/F1 con el umbral que usa
la app (0.55 por defecto). Guarda metrics.json y detections.csv.

Uso:
  python training/scripts/evaluate_saved_model.py \
      --saved-model training/exported_model/saved_model \
      --root training/dataset --split val \
      --out training/eval

Nota: el modelo debe exponer salidas compatibles con TFOD o nombres
equivalentes. Si la exportación usa nombres internos, el script las infiere
por forma, igual que la app.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

try:
    import tensorflow as tf
except ImportError:
    print(
        "ERROR: falta TensorFlow. Instala TensorFlow 2.15 en un entorno Python "
        "3.10/3.11 con: pip install -r training/requirements.txt",
        file=sys.stderr,
    )
    raise SystemExit(2)

from classes import IMAGE_EXTENSIONS, load_label_map, validate_class_order


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saved-model", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path("training/dataset"))
    parser.add_argument("--split", default="val")
    parser.add_argument("--label-map", type=Path, default=Path("training/label_map.pbtxt"))
    parser.add_argument("--out", type=Path, default=Path("training/eval"))
    parser.add_argument("--iou", type=float, default=0.5)
    parser.add_argument("--score-threshold", type=float, default=0.05,
                        help="Piso para generar la curva de AP (no para la app).")
    parser.add_argument("--app-threshold", type=float, default=0.55,
                        help="Umbral de confianza configurado en la app.")
    parser.add_argument("--max-detections", type=int, default=100)
    parser.add_argument("--class-id-offset", type=int, default=1)
    parser.add_argument("--input-type", choices=["auto", "uint8", "float32", "int32"], default="auto")
    parser.add_argument("--normalize", choices=["none", "0-1", "minus1-1", "imagenet"], default="0-1")
    parser.add_argument("--size", type=int, default=320, help="Tamaño si la firma es dinámica.")
    parser.add_argument("--limit", type=int, default=0, help="Limita imágenes para una prueba rápida.")
    parser.add_argument("--input-name", default="", help="Nombre de entrada si la firma es ambigua.")
    return parser.parse_args()


def compact(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower().replace(":", ""))


def shape_list(tensor) -> list[int | None]:
    try:
        return tensor.shape.as_list()
    except AttributeError:
        return list(tensor.shape)


def resolve_outputs(outputs: dict, config: dict) -> dict:
    """Mapea salidas TFOD por nombre y, si hace falta, por forma."""
    entries = list(outputs.items())
    used: set[str] = set()

    def take(wanted: str, exclude: str | None = None):
        target = compact(wanted)
        candidates = []
        for name, tensor in entries:
            if name in used:
                continue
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
            if score:
                candidates.append((score, name, tensor))
        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0], reverse=True)
        _, name, tensor = candidates[0]
        used.add(name)
        return name, tensor

    boxes = take(config.get("boxes", "detection_boxes"), r"raw|anchor|proposal|keypoint|mask|multiclass")
    scores = take(config.get("scores", "detection_scores"), r"raw|anchor|proposal|keypoint|mask|multiclass")
    classes = take(config.get("classes", "detection_classes"))
    count = take(config.get("count", "num_detections"))

    remaining = [(name, tensor) for name, tensor in entries if name not in used]

    if boxes is None:
        for name, tensor in remaining:
            shape = shape_list(tensor)
            if len(shape) == 3 and shape[-1] == 4 and not re.search(r"raw|anchor|proposal|keypoint|mask", compact(name)):
                boxes = (name, tensor)
                used.add(name)
                break
    if count is None:
        for name, tensor in remaining:
            shape = shape_list(tensor)
            if len(shape) <= 1 and (not shape or shape[0] in (1, None)):
                count = (name, tensor)
                used.add(name)
                break

    remaining = [(name, tensor) for name, tensor in entries if name not in used]
    rank2 = [(name, tensor) for name, tensor in remaining if len(shape_list(tensor)) == 2]

    if classes is None and rank2:
        classes = rank2[0]
        used.add(classes[0])
    if scores is None:
        for name, tensor in rank2:
            if name in used:
                continue
            scores = (name, tensor)
            used.add(name)
            break

    return {
        "boxes": boxes,
        "scores": scores,
        "classes": classes,
        "count": count,
    }


def load_ground_truth(xml_path: Path, class_ids: dict[str, int]) -> list[dict]:
    root = ET.parse(xml_path).getroot()
    size = root.find("size")
    if size is None:
        return []
    width = float(size.findtext("width", "0"))
    height = float(size.findtext("height", "0"))
    if width <= 0 or height <= 0:
        return []

    objects = []
    for node in root.findall("object"):
        name = (node.findtext("name") or "").strip()
        if name not in class_ids:
            continue
        box = node.find("bndbox")
        if box is None:
            continue
        xmin = max(0.0, float(box.findtext("xmin", "0"))) / width
        ymin = max(0.0, float(box.findtext("ymin", "0"))) / height
        xmax = min(width, float(box.findtext("xmax", "0"))) / width
        ymax = min(height, float(box.findtext("ymax", "0"))) / height
        if xmax <= xmin or ymax <= ymin:
            continue
        objects.append({
            "class": name,
            "box": [ymin, xmin, ymax, xmax],
        })
    return objects


def iou_yxyx(a: list[float], b: list[float]) -> float:
    y1 = max(a[0], b[0])
    x1 = max(a[1], b[1])
    y2 = min(a[2], b[2])
    x2 = min(a[3], b[3])
    intersection = max(0.0, y2 - y1) * max(0.0, x2 - x1)
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - intersection
    return intersection / union if union > 0 else 0.0


def average_precision(tp: list[int], fp: list[int], total_gt: int) -> float:
    if total_gt == 0:
        return float("nan")
    if not tp:
        return 0.0

    cum_tp = 0
    cum_fp = 0
    recalls = []
    precisions = []
    for hit, miss in zip(tp, fp):
        cum_tp += hit
        cum_fp += miss
        recalls.append(cum_tp / total_gt)
        precisions.append(cum_tp / max(1, cum_tp + cum_fp))

    mrec = [0.0] + recalls + [1.0]
    mpre = [0.0] + precisions + [0.0]
    for index in range(len(mpre) - 2, -1, -1):
        mpre[index] = max(mpre[index], mpre[index + 1])

    ap = 0.0
    for index in range(len(mrec) - 1):
        if mrec[index + 1] != mrec[index]:
            ap += (mrec[index + 1] - mrec[index]) * mpre[index + 1]
    return ap


def prepare_image(path: Path, width: int, height: int, dtype: str, normalize: str):
    raw = tf.io.read_file(str(path))
    image = tf.io.decode_image(raw, channels=3, expand_animations=False)
    image = tf.image.resize(image, [height, width], method="bilinear")
    image = tf.cast(image, tf.float32)
    if dtype == "float32":
        if normalize == "0-1":
            image = image / 255.0
        elif normalize == "minus1-1":
            image = image / 127.5 - 1.0
        elif normalize == "imagenet":
            image = (image - [123.68, 116.779, 103.939]) / [58.393, 57.12, 57.375]
    elif dtype == "uint8":
        image = tf.cast(tf.round(tf.clip_by_value(image, 0, 255)), tf.uint8)
    else:
        image = tf.cast(tf.round(tf.clip_by_value(image, 0, 255)), tf.int32)
    return tf.expand_dims(image, 0)


def main() -> int:
    args = parse_args()
    label_map = load_label_map(args.label_map)
    errors = validate_class_order(label_map)
    if errors:
        print("ERROR: label map inválido:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 2

    image_dir = args.root / "images" / args.split
    annotation_dir = args.root / "annotations" / args.split
    if not image_dir.is_dir() or not annotation_dir.is_dir():
        print(f"ERROR: faltan carpetas para el split {args.split}.", file=sys.stderr)
        return 1

    images = sorted(
        path for path in image_dir.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    )
    if args.limit > 0:
        images = images[:args.limit]
    if not images:
        print("ERROR: no hay imágenes para evaluar.", file=sys.stderr)
        return 1

    print(f"Cargando SavedModel: {args.saved_model}")
    loaded = tf.saved_model.load(str(args.saved_model))
    signature = loaded.signatures.get("serving_default")
    if signature is None:
        print("ERROR: el SavedModel no tiene la firma serving_default.", file=sys.stderr)
        return 1

    input_specs = signature.structured_input_signature[1]
    if not input_specs:
        print("ERROR: no se encontró una entrada en la firma.", file=sys.stderr)
        return 1
    input_name = args.input_name or next(iter(input_specs))
    input_spec = input_specs[input_name]
    input_shape = list(input_spec.shape)

    dtype = args.input_type if args.input_type != "auto" else input_spec.dtype.name
    if dtype not in ("uint8", "float32", "int32"):
        dtype = "float32"
    height = input_shape[1] if len(input_shape) > 2 and input_shape[1] else args.size
    width = input_shape[2] if len(input_shape) > 2 and input_shape[2] else args.size
    print(f"Entrada: {input_name} {input_shape} dtype={input_spec.dtype.name}; usando {width}x{height} {dtype}")

    output_specs = signature.structured_outputs
    print("Salidas:", {name: list(spec.shape) for name, spec in output_specs.items()})
    output_map = resolve_outputs(output_specs, {
        "boxes": "detection_boxes",
        "scores": "detection_scores",
        "classes": "detection_classes",
        "count": "num_detections",
    })
    if not output_map["boxes"] or not output_map["scores"] or not output_map["classes"]:
        print("ERROR: no pude identificar cajas, puntuaciones y clases en la firma.", file=sys.stderr)
        print("Ajusta los nombres en model-config.json o revisa la exportación.", file=sys.stderr)
        return 1

    print(
        "Mapeo:",
        {role: (item[0] if item else None) for role, item in output_map.items()},
    )

    per_class_gt: dict[str, int] = defaultdict(int)
    per_class_detections: dict[str, list[dict]] = defaultdict(list)
    all_ground_truth: dict[str, list[dict]] = {}

    for image_path in images:
        xml_path = annotation_dir / f"{image_path.stem}.xml"
        if not xml_path.exists():
            print(f"AVISO: sin XML para {image_path.name}; se omite.")
            continue
        gt = load_ground_truth(xml_path, label_map)
        all_ground_truth[image_path.stem] = gt
        for item in gt:
            per_class_gt[item["class"]] += 1

        image_tensor = prepare_image(image_path, width, height, dtype, args.normalize)
        outputs = signature(**{input_name: image_tensor})
        image_tensor = None

        boxes = outputs[output_map["boxes"][0]].numpy()[0]
        scores = outputs[output_map["scores"][0]].numpy()[0]
        classes = outputs[output_map["classes"][0]].numpy()[0]
        count_name = output_map["count"][0] if output_map["count"] else None
        count_tensor = outputs[count_name] if count_name else None
        total = int(count_tensor.numpy().reshape(-1)[0]) if count_tensor is not None else len(scores)
        total = min(total, len(boxes), len(scores), len(classes), args.max_detections)

        for index in range(total):
            score = float(scores[index])
            if not math.isfinite(score) or score < args.score_threshold:
                continue
            class_id = int(round(float(classes[index]))) - args.class_id_offset
            if class_id < 0 or class_id >= len(label_map):
                continue
            class_name = next((name for name, value in label_map.items() if value == class_id + 1), None)
            if class_name is None:
                continue
            box = [float(value) for value in boxes[index][:4]]
            per_class_detections[class_name].append({
                "image": image_path.stem,
                "score": score,
                "box": box,
            })

    per_class_ap: dict[str, float | None] = {}
    per_class_counts: dict[str, dict] = {}
    app_tp = app_fp = app_fn = 0

    for class_name in label_map:
        detections = sorted(per_class_detections[class_name], key=lambda item: item["score"], reverse=True)
        gt_by_image = {
            image: [item for item in items if item["class"] == class_name]
            for image, items in all_ground_truth.items()
        }
        used_gt: dict[str, set[int]] = defaultdict(set)
        tp_flags: list[int] = []
        fp_flags: list[int] = []
        app_hits = 0

        for detection in detections:
            candidates = gt_by_image.get(detection["image"], [])
            best_index = -1
            best_iou = 0.0
            for index, gt in enumerate(candidates):
                if index in used_gt[detection["image"]]:
                    continue
                overlap = iou_yxyx(detection["box"], gt["box"])
                if overlap > best_iou:
                    best_iou = overlap
                    best_index = index

            is_true_positive = best_index >= 0 and best_iou >= args.iou
            if is_true_positive:
                used_gt[detection["image"]].add(best_index)
            tp_flags.append(1 if is_true_positive else 0)
            fp_flags.append(0 if is_true_positive else 1)

            if detection["score"] >= args.app_threshold:
                if is_true_positive:
                    app_hits += 1
                    app_tp += 1
                else:
                    app_fp += 1

        gt_count = per_class_gt[class_name]
        ap = average_precision(tp_flags, fp_flags, gt_count)
        per_class_ap[class_name] = None if math.isnan(ap) else round(ap, 4)
        app_fn += gt_count - app_hits
        per_class_counts[class_name] = {
            "ground_truth": gt_count,
            "detections": len(detections),
            "ap50": None if math.isnan(ap) else round(ap, 4),
            "true_positives_app": app_hits,
            "false_positives_app": max(0, sum(
                1 for detection in detections
                if detection["score"] >= args.app_threshold
            ) - app_hits),
            "false_negatives_app": max(0, gt_count - app_hits),
        }

    valid_ap = [value for value in per_class_ap.values() if value is not None]
    map50 = sum(valid_ap) / len(valid_ap) if valid_ap else 0.0
    precision = app_tp / max(1, app_tp + app_fp)
    recall = app_tp / max(1, app_tp + app_fn)
    f1 = 2 * precision * recall / max(1e-9, precision + recall)

    metrics = {
        "saved_model": str(args.saved_model),
        "split": args.split,
        "images": len(images),
        "iou": args.iou,
        "score_threshold_ap": args.score_threshold,
        "app_threshold": args.app_threshold,
        "map50": round(map50, 4),
        "precision_app": round(precision, 4),
        "recall_app": round(recall, 4),
        "f1_app": round(f1, 4),
        "true_positives_app": app_tp,
        "false_positives_app": app_fp,
        "false_negatives_app": app_fn,
        "per_class": per_class_counts,
    }

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    with (args.out / "detections.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["image", "class", "score", "y1", "x1", "y2", "x2"])
        for class_name, detections in per_class_detections.items():
            for detection in detections:
                writer.writerow([
                    detection["image"], class_name, f"{detection['score']:.5f}",
                    *[f"{value:.6f}" for value in detection["box"]],
                ])

    print("\nResultados")
    print(f"mAP@0.5: {map50:.4f}")
    print(f"Con umbral {args.app_threshold:.2f}: precision {precision:.3f}, recall {recall:.3f}, F1 {f1:.3f}")
    print(f"{'Clase':<14}{'GT':>6}{'AP50':>9}{'TP':>6}{'FP':>6}{'FN':>6}")
    for class_name, data in per_class_counts.items():
        ap_text = "n/a" if data["ap50"] is None else f"{data['ap50']:.3f}"
        print(
            f"{class_name:<14}{data['ground_truth']:>6}{ap_text:>9}"
            f"{data['true_positives_app']:>6}{data['false_positives_app']:>6}"
            f"{data['false_negatives_app']:>6}"
        )
    print(f"\nMétricas: {args.out / 'metrics.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
