import hashlib
import os
import sys
import time

from PySide6.QtCore import Qt,QTimer,QLockFile
from PySide6.QtNetwork import QLocalServer,QLocalSocket
from PySide6.QtWidgets import QApplication,QMessageBox
from claude_net import APP_NAME


def run(argv):
    if sys.platform == "darwin":
        import certifi
        os.environ.setdefault("SSL_CERT_FILE", certifi.where())
        if set(argv[1:]) & {"--inline-link", "--inline-site", "--web-check"}:
            return 2
    if len(argv)==3 and argv[1]=="--inline-link":
        from PySide6.QtCore import QUrl
        from claude_net.webcheck import run_inline, _DIRECT_SITE
        link = QUrl(os.environ.pop("AINET_INLINE_DESTINATION", ""), QUrl.StrictMode)
        try:return run_inline(0,_DIRECT_SITE,int(argv[2]),guest=link)
        except ValueError:return 2
    if len(argv)==5 and argv[1]=="--inline-site":
        from claude_net.webcheck import run_inline
        try:return run_inline(int(argv[2]),int(argv[3]),int(argv[4]))
        except ValueError:return 2
    if len(argv)==4 and argv[1]=="--web-check":
        from claude_net.webcheck import run_webcheck
        return run_webcheck(int(argv[2]),int(argv[3]))
    from claude_net.theme import brand
    from claude_net.store import data_dir
    app=QApplication(argv)
    app.setApplicationName(APP_NAME);app.setWindowIcon(brand(64))
    home=data_dir()
    try:home.mkdir(mode=0o700,parents=True,exist_ok=True)
    except OSError:return 2
    name="ClaudeNetManager."+hashlib.sha256(str(home.resolve()).casefold().encode()).hexdigest()[:24]
    stop="--stop" in argv; lock=QLockFile(str(home/"manager.lock"))
    if stop or not lock.tryLock(50):
        sock=QLocalSocket();sock.connectToServer(name)
        if not sock.waitForConnected(2000):
            if stop and lock.tryLock(100):lock.unlock();return 0
            if not stop:QMessageBox.warning(None,APP_NAME,"另一个实例正在启动或无法响应。")
            return 3
        sock.write(b"stop\n" if stop else b"show\n");sock.flush();sock.waitForBytesWritten(1000)
        if not stop:return 0
        reply=b""
        until=time.monotonic()+90
        while b"\n" not in reply and time.monotonic()<until:
            if sock.bytesAvailable() or sock.waitForReadyRead(1000):reply+=bytes(sock.readAll())
            elif sock.state()==QLocalSocket.UnconnectedState:break
        return 0 if reply==b"stopped\n" else 4
    from claude_net.window import MainWindow
    try:win=MainWindow()
    except Exception:
        QMessageBox.critical(None,APP_NAME,"本机配置无法解密或读取。原文件已保留，没有覆盖。");return 2
    server=QLocalServer();server.setSocketOptions(QLocalServer.UserAccessOption)
    # A Unix socket file survives an unclean shutdown. We own the lock here.
    if sys.platform == "darwin":
        QLocalServer.removeServer(name)
    if not server.listen(name):
        QMessageBox.critical(None,APP_NAME,"本地管理通道未能启动。");return 3
    peers=set()
    def accept():
        while server.hasPendingConnections():
            s=server.nextPendingConnection();peers.add(s)
            s.disconnected.connect(lambda peer=s:peers.discard(peer))
            def read(peer=s):
                if not peer.canReadLine():return
                cmd=bytes(peer.readLine(24))
                if cmd==b"show\n":win.showNormal();win.raise_();win.activateWindow();peer.disconnectFromServer()
                elif cmd==b"stop\n":
                    win.pending_account=None
                    win.discovery_status(cancel=True)
                    win.cancel_proxy_test()
                    win.speed_cancel.set()
                    if win.unclosed_test:
                        win.retry_test_shutdown()
                    elif win.session.active:
                        win.mode="stopping";win.session.stop();win.draw()
                    def ack():
                        if peer not in peers:return
                        discovery=win.discovery_status()
                        if discovery=="stop_failed" or win.mode=="stop_failed" or win.session.stop_failed or win.unclosed_test:
                            peer.write(b"stop_failed\n");peer.flush();peer.disconnectFromServer();return
                        if discovery=="running" or win.route_token or win.session.active or win.proxy_testing or win.speed_busy or win.busy:
                            QTimer.singleShot(150,ack);return
                        if win.mode=="stopping":
                            win.clear_evidence();win.draw()
                        peer.write(b"stopped\n");peer.flush();peer.disconnectFromServer()
                    ack()
                else:peer.disconnectFromServer()
            s.readyRead.connect(read)
            if s.canReadLine():read()
    server.newConnection.connect(accept)
    if sys.platform == "darwin":
        from PySide6.QtGui import QAction, QKeySequence
        menu = win.menuBar().addMenu(APP_NAME)
        menu.addAction("显示主窗口", win.restore_window)
        quit_action = menu.addAction("完全退出", win.exit_now)
        quit_action.setMenuRole(QAction.QuitRole)
        quit_action.setShortcut(QKeySequence.Quit)
        app.applicationStateChanged.connect(
            lambda state: win.restore_window() if state == Qt.ApplicationActive
            and not win.isVisible() and not win.closing else None)
    win.show();rc=app.exec();server.close();lock.unlock();return rc


if __name__=="__main__":
    sys.exit(run(sys.argv))
