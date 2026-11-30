"""SVG icons for the app. Qt's SVG image plugin is not always installed (PySide6 on Windows), so the
SVG files are drawn with QtSvg directly into pixmaps of every needed size."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

SIZES = (16, 22, 24, 32, 48, 64, 128, 256)


def svg_icon(path: Path, sizes: tuple[int, ...] = SIZES) -> QIcon:
    """Icon made of pixmaps rendered from the SVG file. Without a theme name: pixmaps always render."""
    renderer = QSvgRenderer(str(path))
    icon = QIcon()
    if not renderer.isValid():
        return icon
    for size in sizes:
        image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        renderer.render(painter)
        painter.end()
        icon.addPixmap(QPixmap.fromImage(image))
    return icon
