#!/usr/bin/env python3
"""Normaliza la orientación EXIF sin mover las cajas Pascal VOC.

LabelImg usa ``QImageReader.setAutoTransform(True)``: dibuja la foto ya girada y
guarda las coordenadas en esa orientación visible. TensorFlow, en cambio,
decodifica los bytes JPEG sin aplicar el EXIF. Este script hornea la rotación en
los píxeles y conserva las cajas, que ya están en la orientación visible.

Se procesan las copias de raw/ y de train/val/test. Por defecto se crea una
copia de seguridad fuera del dataset y un reporte JSON.

Uso:
  python training/scripts/normalize_orientation.py --root training/dataset \
      --backup C:/ruta/segura/orientation-backup --dry-run
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image, ImageOps

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("training/dataset"))
    parser.add_argument("--backup", type=Path, default=None)
    parser.add_argument("--report", type=Path, default=Path("training/orientation-report.json"))
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def image_folders(root: Path) -> list[Path]:
    candidates = [root / "raw" / "images"]
    candidates.extend(root / "images" / split for split in ("train", "val", "test"))
    return [folder for folder in candidates if folder.is_dir()]


def annotation_path(root: Path, image_path: Path) -> Path:
    relative = image_path.relative_to(root)
    if relative.parts[:2] == ("raw", "images"):
        return root / "raw" / "annotations" / f"{image_path.stem}.xml"
    if relative.parts[:1] == ("images",) and len(relative.parts) >= 3:
        return root / "annotations" / relative.parts[1] / f"{image_path.stem}.xml"
    return image_path.with_suffix(".xml")


def update_xml_size(xml_path: Path, width: int, height: int) -> None:
    if not xml_path.exists():
        return
    tree = ET.parse(xml_path)
    root = tree.getroot()
    size = root.find("size")
    if size is None:
        size = ET.SubElement(root, "size")
    for tag, value in (("width", width), ("height", height), ("depth", 3)):
        node = size.find(tag)
        if node is None:
            node = ET.SubElement(size, tag)
        node.text = str(value)
    tree.write(xml_path, encoding="UTF-8", xml_declaration=True)


def main() -> int:
    args = parse_args()
    root = args.root.resolve()
    if not root.is_dir():
        print(f"ERROR: no existe {root}")
        return 2

    files = []
    for folder in image_folders(root):
        files.extend(
            path for path in folder.rglob("*")
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
        )

    changed = []
    for image_path in sorted(set(files)):
        try:
            with Image.open(image_path) as source:
                orientation = int(source.getexif().get(274, 1) or 1)
                if orientation == 1:
                    continue
                original_size = source.size
                transformed = ImageOps.exif_transpose(source)
                new_size = transformed.size
        except Exception as error:  # noqa: BLE001 - reportar archivo concreto
            print(f"ERROR al leer {image_path}: {error}")
            return 1

        xml_path = annotation_path(root, image_path)
        record = {
            "image": str(image_path.relative_to(root)),
            "xml": str(xml_path.relative_to(root)) if xml_path.exists() else None,
            "orientation": orientation,
            "original_size": list(original_size),
            "normalized_size": list(new_size),
        }
        changed.append(record)
        print(
            f"{'SIMULACIÓN' if args.dry_run else 'Normalizando'} "
            f"{record['image']}: EXIF {orientation}, {original_size} -> {new_size}"
        )
        if args.dry_run:
            continue

        if args.backup:
            backup_image = args.backup / image_path.relative_to(root)
            backup_image.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(image_path, backup_image)
            if xml_path.exists():
                backup_xml = args.backup / xml_path.relative_to(root)
                backup_xml.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(xml_path, backup_xml)

        temporary = image_path.with_name(image_path.name + ".orientation-tmp")
        try:
            if image_path.suffix.lower() in {".jpg", ".jpeg"}:
                transformed.save(temporary, format="JPEG", quality=95, optimize=True)
            else:
                transformed.save(temporary, format="PNG", optimize=True)
            temporary.replace(image_path)
            update_xml_size(xml_path, new_size[0], new_size[1])
        finally:
            if temporary.exists():
                temporary.unlink()

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps({"root": str(root), "dry_run": args.dry_run, "changed": changed}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"\nArchivos con orientación normalizada: {len(changed)}")
    print(f"Reporte: {args.report}")
    if args.backup and not args.dry_run:
        print(f"Copia de seguridad: {args.backup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
