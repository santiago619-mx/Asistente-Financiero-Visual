#!/usr/bin/env python3
"""Envuelve un SavedModel TFOD con salidas TFJS de nombres estables.

El exportador de TFOD conserva los nombres de las salidas en la firma, pero
`tensorflowjs_converter` renombra algunas a `Identity`, `Identity_2`, etc. La app
puede inferirlas por forma, pero es frágil: `detection_scores` y
`detection_classes` tienen la misma forma. Este script crea un SavedModel
envolvente cuya firma devuelve exactamente:

  detection_boxes   [1, N, 4]
  detection_scores  [1, N]
  detection_classes [1, N]
  num_detections    [1]

Uso:
  python training/scripts/wrap_saved_model.py \
      --input training/exported_model/saved_model \
      --output training/exported_model/wrapped_saved_model \
      --size 320
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    import tensorflow as tf
except ImportError:
    print("ERROR: falta TensorFlow 2.15.1.", file=sys.stderr)
    raise SystemExit(2)


OUTPUT_KEYS = ("detection_boxes", "detection_scores", "detection_classes", "num_detections")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--size", type=int, default=320)
    parser.add_argument("--signature", default="serving_default")
    parser.add_argument("--force", action="store_true")
    return parser.parse_args()


class DetectionWrapper(tf.Module):
    def __init__(self, model, size: int, signature: str):
        super().__init__()
        self.model = model
        self.signature = signature
        self.size = int(size)

    @tf.function(input_signature=[
        tf.TensorSpec([1, None, None, 3], tf.uint8, name="input_tensor"),
    ])
    def serve(self, image):
        outputs = self.model.signatures[self.signature](input_tensor=image)
        return {key: outputs[key] for key in OUTPUT_KEYS}


def main() -> int:
    args = parse_args()
    if not (args.input / "saved_model.pb").exists():
        print(f"ERROR: no existe {args.input / 'saved_model.pb'}", file=sys.stderr)
        return 2
    if args.output.exists():
        if not args.force:
            print(f"ERROR: {args.output} ya existe. Usa --force.", file=sys.stderr)
            return 2
        import shutil
        shutil.rmtree(args.output)

    print(f"Cargando {args.input}")
    model = tf.saved_model.load(str(args.input))
    if args.signature not in model.signatures:
        print(f"ERROR: no existe la firma {args.signature}.", file=sys.stderr)
        return 2

    wrapper = DetectionWrapper(model, args.size, args.signature)
    concrete = wrapper.serve.get_concrete_function()
    print("Salidas:", sorted(concrete.structured_outputs))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    tf.saved_model.save(
        wrapper,
        str(args.output),
        signatures={"serving_default": concrete},
    )
    print(f"SavedModel envolvente escrito en {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
