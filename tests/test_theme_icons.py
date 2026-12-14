"""Check the physical pixels rendered by Qt for fractional and high-density displays."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QByteArray, QEvent, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from claude_net.theme import from_svg, icon, icon_label


class ThemeIcons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_requested_scale_matches_direct_vector_render(self):
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
               '<path fill="none" stroke="#54619b" stroke-width="1.65" '
               'd="M2 17C5 16 7 4 12 4s6 13 10 13"/></svg>')
        glyph = from_svg(svg, 17)
        renderer = QSvgRenderer(QByteArray(svg.encode()))
        for scale in (1, 1.25, 1.5, 1.75, 2, 2.25, 2.5, 3, 3.5, 4, 5):
            with self.subTest(scale=scale):
                pixels = QSize(17, 17) * scale
                expected = QPixmap(pixels)
                expected.fill(Qt.transparent)
                with QPainter(expected) as painter:
                    painter.setRenderHint(QPainter.Antialiasing)
                    renderer.render(painter)
                result = glyph.pixmap(QSize(17, 17), scale)
                self.assertEqual(result.size(), pixels)
                self.assertAlmostEqual(result.devicePixelRatioF(), scale)
                result.setDevicePixelRatio(1)
                self.assertEqual(result.toImage(), expected.toImage())

    def test_service_colors_and_silhouettes_survive_small_icon_sizes(self):
        colors = {"chat":"#26746a", "app":"#c66442", "gravity":"#486cce", "spark":"#486cce",
                  "shield":"#65728d", "route":"#596ab1", "link":"#576887", "refresh":"#576887",
                  "eye":"#737670", "eyeOff":"#737670"}
        for scale in (1, 1.25, 2, 4):
            silhouettes = set()
            for name, color in colors.items():
                with self.subTest(name=name, scale=scale):
                    image = icon(name, color, 17).pixmap(QSize(17, 17), scale).toImage()
                    points = {(x, y) for y in range(image.height()) for x in range(image.width())
                              if image.pixelColor(x, y).alpha() > 128}
                    self.assertGreater(len(points), image.width() * image.height() // 10)
                    self.assertNotIn(frozenset(points), silhouettes)
                    silhouettes.add(frozenset(points))
                    self.assertTrue(all(0 < x < image.width()-1 and 0 < y < image.height()-1 for x, y in points))
                    if name == "spark":
                        self.assertGreater(len({image.pixelColor(x,y).red() for x,y in points}), 8)
                    else:
                        self.assertIn(QColor(color).name(), {image.pixelColor(x,y).name() for x,y in points})

    def test_label_and_disabled_button_variants(self):
        label = icon_label("eye", "#737670", 18)
        try:
            label.show()
            self.qt.processEvents()
            self.assertEqual(label.size(), QSize(18, 18))
            self.assertAlmostEqual(label.pixmap().devicePixelRatioF(), label.devicePixelRatioF())
            label.clear()
            self.qt.sendEvent(label, QEvent(QEvent.DevicePixelRatioChange))
            self.assertEqual(label.pixmap().size(), QSize(18,18) * label.devicePixelRatioF())
            self.assertAlmostEqual(label.pixmap().devicePixelRatioF(), label.devicePixelRatioF())
            normal = icon("eye").pixmap(QSize(20, 20), 2, QIcon.Normal)
            disabled = icon("eye").pixmap(QSize(20, 20), 2, QIcon.Disabled)
            self.assertEqual(disabled.size(), normal.size())
            self.assertNotEqual(disabled.toImage(), normal.toImage())
        finally:
            label.close()
