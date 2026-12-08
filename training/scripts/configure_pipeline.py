#!/usr/bin/env python3
"""Configura un pipeline.config de TFOD para las 11 clases del proyecto.

Parte del pipeline.config del checkpoint COCO SSD MobileNetV2 FPNLite 320 y
ajusta clases, rutas, batch, pasos y tasa de aprendizaje. Evita editar el
textproto a mano y deja una configuración reproducible.

Uso:
  python training/scripts/configure_pipeline.py \
      --base-config C:/ruta/pipeline.config \
      --checkpoint C:/ruta/checkpoint/ckpt-0 \
      --output training/pipeline.config \
      --batch-size 8 --num-steps 2500 --learning-rate 0.01
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    import tensorflow as tf  # noqa: F401 - config_util lo necesita
    from object_detection.utils import config_util
except ImportError as error:
    print(
        "ERROR: faltan TensorFlow y/o la API TFOD. Activa el entorno de "
        "entrenamiento y define PYTHONPATH (ver training/README.md).\n"
        f"Detalle: {error}",
        file=sys.stderr,
    )
    raise SystemExit(2)

from classes import CLASS_ORDER


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-config", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True,
                        help="Prefijo del checkpoint, normalmente .../checkpoint/ckpt-0")
    parser.add_argument("--output", type=Path, default=Path("training/pipeline.config"))
    parser.add_argument("--train-record", type=Path,
                        default=Path("training/dataset/tfrecords/train.record"))
    parser.add_argument("--val-record", type=Path,
                        default=Path("training/dataset/tfrecords/val.record"))
    parser.add_argument("--label-map", type=Path, default=Path("training/label_map.pbtxt"))
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--num-steps", type=int, default=2500)
    parser.add_argument("--learning-rate", type=float, default=0.01)
    parser.add_argument("--warmup-steps", type=int, default=200)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    for path, label in (
        (args.base_config, "pipeline base"),
        (args.checkpoint.with_suffix(".index"), "checkpoint"),
        (args.train_record, "train.record"),
        (args.val_record, "val.record"),
        (args.label_map, "label_map.pbtxt"),
    ):
        if not path.exists():
            print(f"ERROR: no existe {label}: {path}", file=sys.stderr)
            return 2

    configs = config_util.get_configs_from_pipeline_file(str(args.base_config))
    model = configs["model"]
    train = configs["train_config"]
    train_input = configs["train_input_config"]
    eval_input = configs["eval_input_configs"][0]

    model.ssd.num_classes = len(CLASS_ORDER)
    train.batch_size = args.batch_size
    train.num_steps = args.num_steps
    train.fine_tune_checkpoint = str(args.checkpoint.resolve())
    train.fine_tune_checkpoint_type = "detection"
    # El checkpoint COCO es TF2; se conserva la versión V2 del pipeline base.
    train.sync_replicas = False
    train.replicas_to_aggregate = 1

    optimizer = train.optimizer.momentum_optimizer
    learning_rate = optimizer.learning_rate.cosine_decay_learning_rate
    learning_rate.learning_rate_base = args.learning_rate
    learning_rate.total_steps = args.num_steps
    learning_rate.warmup_learning_rate = min(0.001, args.learning_rate / 10)
    learning_rate.warmup_steps = args.warmup_steps

    train_input.label_map_path = str(args.label_map)
    train_input.tf_record_input_reader.input_path[0] = str(args.train_record)
    eval_input.label_map_path = str(args.label_map)
    eval_input.tf_record_input_reader.input_path[0] = str(args.val_record)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    pipeline_config = config_util.create_pipeline_proto_from_configs(configs)
    config_util.save_pipeline_config(pipeline_config, str(args.output.parent))
    generated = args.output.parent / "pipeline.config"
    if generated.resolve() != args.output.resolve():
        generated.replace(args.output)

    print(f"Pipeline escrito en {args.output}")
    print(f"Clases: {len(CLASS_ORDER)} | batch: {args.batch_size} | pasos: {args.num_steps}")
    print(f"Checkpoint: {train.fine_tune_checkpoint}")
    print(f"Train: {train_input.tf_record_input_reader.input_path[0]}")
    print(f"Val:   {eval_input.tf_record_input_reader.input_path[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
