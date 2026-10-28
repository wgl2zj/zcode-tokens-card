"""入口:应用装配(单实例唤醒、系统托盘、数据轮询、窗口位置恢复、ZCode 聚焦联动)。

用量轮询读本地库(1.5s);套餐额度轮询走外部 HTTP(60s,后台线程),
两条链路互不影响:额度失败只影响卡片"套餐"页的状态行。
托盘右键「配置…」打开独立的套餐 API Key 配置窗口(不占卡片空间),
保存后立即换 key 重起额度线程(见 _apply_quota_key)。
"""

import ctypes
import sys
import time
from ctypes import wintypes

from PySide6.QtCore import QPoint, QRect, Qt, QThread, QTimer, Signal
from PySide6.QtGui import (QAction, QColor, QCursor, QFont, QIcon, QPainter,
                           QPixmap)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QMenu, QSystemTrayIcon)

import autostart
import card as card_mod
import config as cfg
import config_window
import current
import quota
import reader
import stats as S
from theme import (POLL_MS, QUOTA_POLL_MS, RATE_FRESH_MS,
                   RATE_MODEL_CANDIDATES, WIN_H, WIN_W)

SERVER_NAME = "zcode-tokens-float-card"
FOCUS_CHECK_MS = 400

_u32 = ctypes.windll.user32
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)


def foreground_process_name() -> str:
    """前台窗口所属进程的 exe 全路径;取不到返回空串。"""
    hwnd = _u32.GetForegroundWindow()
    if not hwnd:
        return ""
    pid = wintypes.DWORD()
    _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    h = _k32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(512)
        if _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        _k32.CloseHandle(h)


def make_tray_icon() -> QIcon:
    """自绘托盘图标(深底圆角 + 绿色 Z),不依赖图片文件。"""
    pm = QPixmap(32, 32)
    pm.fill(QColor(0, 0, 0, 0))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QColor("#262a31"))
    p.setBrush(QColor("#0f1115"))
    p.drawRoundedRect(1, 1, 30, 30, 7, 7)
    p.setPen(QColor("#3ddc84"))
    f = QFont("Consolas")
    f.setPixelSize(16)
    f.setBold(True)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignCenter, "Z")
    p.end()
    return QIcon(pm)


def notify_running_instance() -> bool:
    """已有实例在运行时向其发"show"并返回 True;否则 False。"""
    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if sock.waitForConnected(300):
        sock.write(b"show\n")
        sock.flush()
        sock.waitForBytesWritten(300)
        sock.disconnectFromServer()
        return True
    return False


def _quota_error_text(exc: Exception) -> str:
    """把取数异常压成状态行短文案(网络细节留 last_route,不上界面)。"""
    if isinstance(exc, quota.QuotaError):
        return str(exc).split(";")[-1].strip() or "额度取数失败"
    return f"额度取数失败（{type(exc).__name__}）"


class _QuotaThread(QThread):
    """后台额度轮询:HTTP 请求不占 UI 线程。

    单轮失败只上报错误文案(卡片保留上次数值并标陈旧),线程继续下一轮;
    分片睡眠以便退出时快速收敛。
    """

    result = Signal(object, str, float)   # (windows | None, 错误文案, epoch 秒)

    def __init__(self, key: str, interval_ms: int, parent=None):
        super().__init__(parent)
        self._key = key
        self._interval_s = max(5.0, interval_ms / 1000.0)
        self._stop = False

    def run(self) -> None:
        # 出口候选(Fetcher)在线程内创建并复用:记住首个成功出口
        fetcher = quota.Fetcher()
        while not self._stop:
            try:
                q = quota.fetch_usage(self._key, fetcher=fetcher)
                self.result.emit(q.windows, "", q.fetched_at.timestamp())
            except Exception as exc:          # 含 QuotaError 与未预期异常
                self.result.emit(None, _quota_error_text(exc), 0.0)
            slept = 0.0
            while slept < self._interval_s and not self._stop:
                time.sleep(0.2)
                slept += 0.2

    def stop(self) -> None:
        self._stop = True


class App:
    """装配卡片、托盘、轮询与单实例服务。"""

    def __init__(self, app: QApplication):
        self.app = app
        self.card = card_mod.FloatCard()
        self._restore_pos()
        self.card.show()

        # 托盘
        self.tray = QSystemTrayIcon(make_tray_icon())
        menu = QMenu()
        self.follow = QAction("仅 ZCode 聚焦时显示", menu, checkable=True)
        self.follow.toggled.connect(self._apply_focus)
        self.follow.setChecked(True)
        # 自启动勾选状态取自注册表现状;先设状态再连信号,避免初始化触发一次冗余写
        self.autostart = QAction("开机自启动", menu, checkable=True)
        self.autostart.setChecked(autostart.is_enabled())
        self.autostart.toggled.connect(self._toggle_autostart)
        act_config = QAction("配置…", menu)
        act_config.triggered.connect(self.open_config)
        act_toggle = QAction("显示 / 隐藏", menu)
        act_toggle.triggered.connect(self._toggle_card)
        act_quit = QAction("退出", menu)
        act_quit.triggered.connect(self.quit)
        menu.addAction(self.follow)
        menu.addAction(self.autostart)
        menu.addAction(act_config)
        menu.addAction(act_toggle)
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.setToolTip("ZCode 用量")
        self.tray.show()
        # 自启动路径自愈:exe/仓库挪位后旧条目指向失效路径,启动时自动修正
        # (条目不存在说明用户未开启,sync 不会擅自打开);修复失败静默,不影响启动
        try:
            autostart.sync()
        except OSError:
            pass
        self.app.aboutToQuit.connect(self._cleanup)

        # 聚焦联动:ZCode.exe(或卡片自身)为前台 → 显示,否则隐藏
        self.focus_timer = QTimer(self.app)
        self.focus_timer.timeout.connect(self._apply_focus)
        self.focus_timer.start(FOCUS_CHECK_MS)

        # 单实例服务:收到 "show" 唤醒窗口
        QLocalServer.removeServer(SERVER_NAME)
        self.server = QLocalServer()
        self.server.newConnection.connect(self._on_connection)
        self.server.listen(SERVER_NAME)

        # 数据轮询
        self.conn = None
        self._resolver = current.SessionResolver()
        self.poll = QTimer(self.app)
        self.poll.timeout.connect(self._poll)
        self._poll()
        self.poll.start(POLL_MS)

        # 套餐额度轮询(tab 1):没配 Key 就不起线程,直接置未配置提示。
        # key 取自界面配置(托盘「配置…」写入 state.json),无配置时按
        # 环境变量 → ZCode 配置自动发现回落,裁决规则见 quota.resolve_key。
        self.quota_thread: _QuotaThread | None = None
        self.quota_key = ""            # 实际生效的 key(空 = 未配置)
        self.config_win: config_window.KeyConfigWindow | None = None
        self._apply_quota_key(cfg.load().get("quota_api_key") or "")

    # —— 窗口位置 ——
    def _restore_pos(self) -> None:
        pos = cfg.load()
        x, y = pos.get("pos_x"), pos.get("pos_y")
        if not isinstance(x, int) or not isinstance(y, int) \
                or not self._on_screen(x, y):
            screen = self.card.screen().availableGeometry()
            # 默认落位:主屏右下角(任务栏上方),贴近 ZCode 最大化时的右下空白区
            x = screen.right() - WIN_W - 20
            y = screen.bottom() - WIN_H - 14
        self.card.move(x, y)

    @staticmethod
    def _on_screen(x: int, y: int) -> bool:
        wr = QRect(x, y, WIN_W, WIN_H)
        return any(s.geometry().intersects(wr) for s in QApplication.screens())

    # —— 托盘 / 生命周期 ——
    def _apply_focus(self) -> None:
        """跟随模式:ZCode 或卡片自身为前台 → 显示,否则隐藏;拖动中不打断。"""
        if not self.follow.isChecked():
            if not self.card.isVisible():
                self.card.show()
            return
        if self.card._drag_offset is not None:
            return
        fg = _u32.GetForegroundWindow()
        if fg == int(self.card.winId()):
            visible = True
        else:
            exe = foreground_process_name().lower()
            visible = exe.endswith("zcode.exe")
        if visible and not self.card.isVisible():
            self.card.show()
        elif not visible and self.card.isVisible():
            self.card.hide()

    def _toggle_card(self) -> None:
        if self.card.isVisible():
            self.card.hide()
        else:
            self.card.show()
            self.card.raise_()

    def _toggle_autostart(self, checked: bool) -> None:
        """勾选切换写/删 HKCU Run 键;失败回弹勾选并气泡提示。"""
        try:
            (autostart.enable if checked else autostart.disable)()
        except OSError as exc:
            self.autostart.blockSignals(True)
            self.autostart.setChecked(not checked)
            self.autostart.blockSignals(False)
            self.tray.showMessage("ZCode 用量",
                                  f"开机自启动设置失败：{exc}",
                                  QSystemTrayIcon.Warning, 3000)

    def _on_connection(self) -> None:
        sock = self.server.nextPendingConnection()
        sock.readyRead.connect(
            lambda: (sock.readAll() == b"show\n" and self._show_card()))
        sock.disconnected.connect(sock.deleteLater)

    def _show_card(self) -> None:
        self.card.show()
        self.card.raise_()

    def _cleanup(self) -> None:
        self.card.save_pos()
        self.tray.hide()
        if self.quota_thread is not None:
            self.quota_thread.stop()
            self.quota_thread.wait(2000)      # 分片睡眠,最坏 0.2s 内退出
        if self.conn is not None:
            self.conn.close()

    def quit(self) -> None:
        self.app.quit()

    # —— 套餐 API Key 配置(托盘右键「配置…」;独立窗口,不占卡片空间) ——
    def open_config(self) -> None:
        """打开配置窗口;已开着则按当前配置刷新内容并置前,不开第二个。"""
        note, problem = self.card.quota_fetch_note()
        configured = cfg.load().get("quota_api_key") or ""
        resolved = quota.resolve_key(configured)
        # 每次打开都重扫 ZCode 配置:期间新增的供应商 key 也能立刻选到
        candidates = quota.discover_keys()
        if self.config_win is None:
            self.config_win = config_window.KeyConfigWindow(
                candidates, configured, resolved, note, problem)
            self.config_win.key_saved.connect(self._apply_quota_key)
            self._center_config()
        else:
            self.config_win.refresh(candidates, configured, resolved,
                                    note, problem)
        self.config_win.show()
        self.config_win.raise_()
        self.config_win.activateWindow()

    def _center_config(self) -> None:
        """首次打开时落在鼠标所在屏幕中央(位置不持久化,拖动即本会话内保持)。"""
        win = self.config_win
        screen = QApplication.screenAt(QCursor.pos()) or self.card.screen()
        center = screen.availableGeometry().center()
        win.move(center - QPoint(win.width() // 2, win.height() // 2))

    def _apply_quota_key(self, configured: str) -> None:
        """按界面配置换 key:停旧线程 → 起新线程(启动即取一次,不等 60s 周期)。

        key 为空 = 未配置(不起线程,置灰字提示)。换 key 后旧线程的信号先断开,
        避免它把上一条 key 的结果回灌到界面。
        """
        if self.quota_thread is not None:
            old, self.quota_thread = self.quota_thread, None
            try:
                old.result.disconnect()
            except (RuntimeError, TypeError):
                pass                        # 未连接/已断开都无所谓
            old.stop()
            old.wait(2000)                  # 分片睡眠,最坏 0.2s 内收敛
            old.setParent(None)
            old.deleteLater()
        resolved = quota.resolve_key(configured)
        self.quota_key = resolved.key
        self.card.set_quota_key_label(
            resolved.masked if resolved.source == "config" else "")
        if resolved.key:
            self.quota_thread = _QuotaThread(resolved.key, QUOTA_POLL_MS,
                                             self.app)
            self.quota_thread.result.connect(self._on_quota)
            self.quota_thread.start()
        else:
            self.card.set_quota_error("未配置 OpenCode Go（需 API Key）",
                                      kind="config")

    # —— 数据轮询 ——
    def _poll(self) -> None:
        try:
            if self.conn is None:
                self.conn = reader.open_ro()
            start = S.today_start_ms()
            d = S.aggregate(reader.fetch_day_rows(self.conn, start))
            d["models"] = reader.fetch_top_models(self.conn, start, 3)
            # 生成速率 + 首字耗时:每个模型取固定条数候选(返回行数只随模型数
            # 增长,不随表增长);只算 output,与含缓存的"今日总量"口径不同,
            # 故单独取数
            gen = reader.fetch_last_gen_rows(self.conn, start,
                                             RATE_MODEL_CANDIDATES)
            (d["rate"], d["model_rates"],
             d["active_models"], d["model_ttfts"]) = S.gen_rates(
                gen, time.time() * 1000, RATE_FRESH_MS)
            d["cur"] = self._current_session()
            self.card.set_data(d)
        except Exception as exc:  # 库锁/schema 变化/路径缺失 → 降级显示
            self.conn = None
            self.card.set_error(f"{type(exc).__name__}")

    def _on_quota(self, windows, error: str, fetched_at: float) -> None:
        """额度轮询结果落地:成功更新数值,失败只改状态(保留上次值)。"""
        if windows:
            self.card.set_quota(windows, fetched_at)
        else:
            self.card.set_quota_error(error or "额度取数失败")

    def _current_session(self) -> dict | None:
        """当前查看会话的用量:库内最近活跃为主,leveldb 切换动作可覆盖。

        leveldb 解析失败静默降级为"最近活跃会话";库错误由 _poll 统一
        走数据源异常路径。查询条数固定,不随 model_usage 行数增长。
        """
        latest = reader.fetch_latest_session(self.conn)
        if latest is None:
            return None
        sid, _, active_ms = latest
        sid = self._resolver.resolve(current.scan_candidates(),
                                     sid, active_ms, time.time() * 1000)
        if sid is None:
            return None
        total, inp, outp, cach = reader.fetch_session_usage(self.conn, sid)
        return {"title": reader.fetch_session_title(self.conn, sid),
                "total": total, "input": inp, "output": outp,
                "cache": cach}


def main() -> None:
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("ZCode 用量")
    if notify_running_instance():
        sys.exit(0)
    a = App(app)
    if not a.server.isListening():
        # 兜底:监听失败说明存在并发实例(极端时序),唤醒对方并退出自己,
        # 绝不出现两个完整实例并存。
        if notify_running_instance():
            sys.exit(0)
        sys.exit(1)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
