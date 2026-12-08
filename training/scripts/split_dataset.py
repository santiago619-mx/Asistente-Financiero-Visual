#!/usr/bin/env python3
"""Divide un dataset Pascal VOC plano en train/val/test de forma estratificada.

Entrada esperada:
  training/dataset/raw/images/*.jpg
  training/dataset/raw/annotations/*.xml

Salida:
  training/dataset/images/{train,val,test}/*.jpg
  training/dataset/annotations/{train,val,test}/*.xml

Uso:
  python training/scripts/split_dataset.py --images training/dataset/raw/images \
      --annotations training/dataset/raw/annotations --output training/dataset

La división es reproducible con --seed. Si un XML contiene varias clases, se
usa la clase del primer objeto para agrupar; así se evita que una misma sesión
de fotos quede repartida entre train y val.
"""

from __future__ import annotations

import argparse
import random
import shutil
import sys
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

from classes import IMAGE_EXTENSIONS


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images", type=Path, default=Path("training/dataset/raw/images"))
    parser.add_argument("--annotations", type=Path, default=Path("training/dataset/raw/annotations"))
    parser.add_argument("--output", type=Path, default=Path("training/dataset"))
    parser.add_argument("--train", type=float, default=0.80)
    parser.add_argument("--val", type=float, default=0.10)
    parser.add_argument("--test", type=float, default=0.10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--force", action="store_true", help="Sobrescribe archivos existentes.")
    return parser.parse_args()


def find_images(folder: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for path in sorted(folder.iterdir()):
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS:
            if path.stem in found:
                raise SystemExit(f"Hay dos imágenes con el mismo nombre base: {path.name}")
            found[path.stem] = path
    return found


def primary_class(xml_path: Path) -> str | None:
    try:
        root = ET.parse(xml_path).getroot()
    except ET.ParseError:
        return None
    for node in root.findall("object"):
        name = (node.findtext("name") or "").strip()
        if name:
            return name
    return None


def allocate(count: int, ratios: dict[str, float]) -> dict[str, int]:
    """Reparte un grupo estratificado respetando 80/10/10 y los mínimos.

    Con grupos pequeños (una clase con 21–33 fotos) redondear cada split por
    separado deja val/test casi vacíos. Este reparto usa cuotas ideales, fuerza
    al menos un ejemplo por split cuando hay suficientes fotos y asigna los
    residuos por mayor fracción. Así una clase de 26 fotos queda 20/3/3 en vez
    de 24/1/1.
    """
    splits = list(ratios)
    if count <= 0:
        return {split: 0 for split in splits}

    # Para 1 o 2 fotos no se puede llenar train/val/test; se prioriza train.
    if count < len(splits):
        result = {split: 0 for split in splits}
        for split in splits[:count]:
            result[split] = 1
        return result

    ideal = {split: count * ratios[split] for split in splits}
    result = {split: max(1, int(ideal[split])) for split in splits}

    # Si los mínimos se pasaron del total, quita del split con más ejemplos.
    while sum(result.values()) > count:
        candidates = [split for split in splits if result[split] > 1]
        if not candidates:
            break
        largest = max(candidates, key=lambda split: result[split])
        result[largest] -= 1

    # Reparte el residuo por mayor fracción; en empate gana train.
    while sum(result.values()) < count:
        split = max(splits, key=lambda item: (ideal[item] - int(ideal[item]), ratios[item]))
        result[split] += 1

    return result


def main() -> int:
    args = parse_args()
    ratios = {"train": args.train, "val": args.val, "test": args.test}
    total_ratio = sum(ratios.values())
    if abs(total_ratio - 1.0) > 1e-6:
        print(f"ERROR: las proporciones deben sumar 1.0 (suman {total_ratio:.3f}).", file=sys.stderr)
        return 2
    if not args.images.is_dir() or not args.annotations.is_dir():
        print("ERROR: no existen las carpetas de imágenes o anotaciones.", file=sys.stderr)
        return 2

    images = find_images(args.images)
    xmls = {path.stem: path for path in args.annotations.glob("*.xml")}
    if not xmls:
        print("ERROR: no se encontraron XML.", file=sys.stderr)
        return 2

    # --force debe reemplazar la división, no mezclar archivos de una corrida
    # anterior. Sin esto, una foto reasignada queda duplicada en train y val.
    if args.force:
        for split in ratios:
            for folder in (
                args.output / "images" / split,
                args.output / "annotations" / split,
            ):
                if folder.is_dir():
                    shutil.rmtree(folder)

    paired = sorted(set(images) & set(xmls))
    missing_xml = sorted(set(images) - set(xmls))
    missing_image = sorted(set(xmls) - set(images))

    if missing_xml:
        print(f"AVISO: {len(missing_xml)} imágenes sin XML se omiten: {missing_xml[:5]}")
    if missing_image:
        print(f"AVISO: {len(missing_image)} XML sin imagen se omiten: {missing_image[:5]}")
    if not paired:
        print("ERROR: no hay pares imagen/XML.", file=sys.stderr)
        return 2

    groups: dict[str, list[str]] = defaultdict(list)
    unlabeled: list[str] = []
    for stem in paired:
        name = primary_class(xmls[stem])
        if name:
            groups[name].append(stem)
        else:
            unlabeled.append(stem)

    rng = random.Random(args.seed)
    assignments: dict[str, list[str]] = {split: [] for split in ratios}
    for name in sorted(groups):
        stems = sorted(groups[name])
        rng.shuffle(stems)
        allocation = allocate(len(stems), ratios)
        cursor = 0
        for split in ("train", "val", "test"):
            take = allocation.get(split, 0)
            assignments[split].extend(stems[cursor:cursor + take])
            cursor += take

    # Los archivos sin objeto se reparten al final, solo en train/val.
    for stem in sorted(unlabeled):
        assignments["train" if rng.random() < 0.85 else "val"].append(stem)

    for split, stems in assignments.items():
        if not stems:
            print(f"AVISO: el split {split} quedó vacío.")
            continue
        image_dir = args.output / "images" / split
        annotation_dir = args.output / "annotations" / split
        image_dir.mkdir(parents=True, exist_ok=True)
        annotation_dir.mkdir(parents=True, exist_ok=True)

        for stem in stems:
            destination_image = image_dir / images[stem].name
            destination_xml = annotation_dir / xmls[stem].name
            if not args.force and (destination_image.exists() or destination_xml.exists()):
                print(f"ERROR: ya existe {destination_image}; usa --force.", file=sys.stderr)
                return 1
            shutil.copy2(images[stem], destination_image)
            shutil.copy2(xmls[stem], destination_xml)

        print(f"{split:>5}: {len(stems):>4} imágenes")

    print("\nListo. Ejecuta ahora:")
    print("  python training/scripts/validate_dataset.py --root training/dataset --strict")
    print("  python training/scripts/prepare_tfrecords.py --root training/dataset")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
