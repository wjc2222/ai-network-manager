"""Native forms retain keyboard access, privacy, and alignment across display states."""
import os
import unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QPushButton
from PySide6.QtTest import QTest
from claude_net.theme import CSS, DisclosureButton, Toggle, Choice, button, search_box, init_fonts
from claude_net.dialogs import AccountForm


class Controls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        init_fonts(cls.app)

    def setUp(self):
        self.host = QWidget()
        self.host.setStyleSheet(CSS)
        self.layout = QVBoxLayout(self.host)

    def tearDown(self):
        self.host.close()
        self.host.deleteLater()
        self.app.processEvents()

    def test_switch_mouse_keyboard_and_disabled(self):
        control=Toggle("显示")
        self.layout.addWidget(control)
        self.host.show()
        self.app.processEvents()
        QTest.mouseClick(control, Qt.LeftButton)
        self.assertTrue(control.isChecked())
        QTest.keyClick(control, Qt.Key_Space)
        self.assertFalse(control.isChecked())
        control.setDisabled(True)
        QTest.mouseClick(control, Qt.LeftButton)
        self.assertFalse(control.isChecked())

    def test_disclosure_whole_row_direction_keys_and_space(self):
        control = DisclosureButton("网络工具")
        self.layout.addWidget(control)
        self.host.show()
        self.app.processEvents()
        changed = []
        control.toggled.connect(changed.append)
        control.setFocus()
        for key in (Qt.Key_Right, Qt.Key_Right, Qt.Key_Left, Qt.Key_Left, Qt.Key_Space):
            QTest.keyClick(control, key)
        self.assertEqual(changed, [True, False, True])
        QTest.mouseClick(control, Qt.LeftButton, pos=control.rect().topRight() + QPoint(-3, 4))
        self.assertEqual(changed, [True, False, True, False])

    def test_combo_search_and_button_states(self):
        cb=Choice();cb.addItems(["选项甲","选项乙"])
        edit=search_box()
        click=[]
        run=button("检查","primary",lambda:click.append(True),"scan")
        for control in (cb,edit,run):self.layout.addWidget(control)
        self.host.show()
        self.app.processEvents()
        QTest.keyClick(cb,Qt.Key_Down)
        self.assertEqual(cb.currentIndex(),1)
        cb.showPopup()
        self.app.processEvents()
        self.assertTrue(cb.view().isVisible())
        cb.hidePopup()
        edit.setFocus()
        QTest.keyClicks(edit,"tcp")
        self.assertEqual(edit.text(),"tcp")
        QTest.mouseMove(run,run.rect().center())
        self.app.processEvents()
        self.assertFalse(run.grab().isNull())
        run.setDisabled(True)
        QTest.mouseClick(run,Qt.LeftButton)
        self.assertFalse(click)
        run.setEnabled(True)
        QTest.mouseClick(run,Qt.LeftButton)
        self.assertEqual(click,[True])

    def test_alias_and_account_mask(self):
        n=dict(type="http",name="Hidden",server="sample.net",port=443)
        s=dict(id="sub",name="sample",nodes=[n,dict(n,name="Alias")])
        form=AccountForm(self.host,dict(subscriptions=[s]))
        self.assertEqual(form.front.count(),3)
        self.assertEqual(form.front.itemText(2),"节点 02")
        self.assertEqual(form.front.itemText(1),"节点 01")
        for elem in (form.ip,form.server,form.user,form.secret):
            elem.setText("example")
            self.assertNotIn("example",elem.displayText())
        form.close()
