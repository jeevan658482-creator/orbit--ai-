"""Single application instance guard and activation channel using Qt local IPC."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QCoreApplication, QObject, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket


DEFAULT_INSTANCE_NAME = "orbit-desktop-single-instance-v1"


class SingleInstanceGuard(QObject):
    """Ensures a single running Orbit instance and forwards activation commands."""

    def __init__(
        self,
        server_name: str = DEFAULT_INSTANCE_NAME,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._server_name = server_name
        self._server: QLocalServer | None = None
        self._on_command: Callable[[str], None] | None = None
        self._pending_sockets: list[QLocalSocket] = []

    @property
    def is_listening(self) -> bool:
        return self._server is not None and self._server.isListening()

    def _notify_socket(self, probe: QLocalSocket, command: str, timeout_ms: int) -> None:
        payload = ((command.strip() or "show_chat") + "\n").encode("utf-8")
        probe.write(payload)
        probe.flush()
        probe.waitForBytesWritten(timeout_ms)
        if probe.waitForReadyRead(min(150, timeout_ms)):
            probe.readAll()
            probe.disconnectFromServer()
            probe.deleteLater()
            return

        # If running on the same thread (e.g., unit tests), let event loop deliver before closing.
        if QCoreApplication.instance() is not None:
            self._pending_sockets.append(probe)

            def _cleanup() -> None:
                if probe not in self._pending_sockets:
                    return
                self._pending_sockets.remove(probe)
                probe.disconnectFromServer()
                probe.deleteLater()

            probe.readyRead.connect(_cleanup)
            QTimer.singleShot(250, _cleanup)
        else:
            probe.disconnectFromServer()
            probe.deleteLater()

    def try_acquire_or_notify(
        self,
        command: str = "show_chat",
        *,
        on_command: Callable[[str], None] | None = None,
        timeout_ms: int = 350,
    ) -> bool:
        """Return True if this process owns the instance lock; False if notified existing one."""
        probe = QLocalSocket(self)
        probe.connectToServer(self._server_name)
        if probe.waitForConnected(timeout_ms):
            self._notify_socket(probe, command, timeout_ms)
            return False
        probe.deleteLater()

        QLocalServer.removeServer(self._server_name)
        server = QLocalServer(self)
        if not server.listen(self._server_name):
            probe2 = QLocalSocket(self)
            probe2.connectToServer(self._server_name)
            if probe2.waitForConnected(timeout_ms):
                self._notify_socket(probe2, command, timeout_ms)
                return False
            probe2.deleteLater()
            return True

        self._on_command = on_command
        self._server = server
        server.newConnection.connect(self._handle_connection)
        return True

    def _handle_connection(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            if socket is None:
                continue
            socket.readyRead.connect(lambda s=socket: self._read_client_command(s))
            socket.disconnected.connect(socket.deleteLater)
            if socket.bytesAvailable() > 0:
                self._read_client_command(socket)

    def _read_client_command(self, socket: QLocalSocket) -> None:
        raw = bytes(socket.readAll()).decode("utf-8", errors="ignore").strip()
        if not raw:
            return
        socket.write(b"ok\n")
        socket.flush()
        if self._on_command is not None:
            for line in raw.splitlines():
                cmd = line.strip()
                if cmd:
                    self._on_command(cmd)

    def release(self) -> None:
        for sock in list(self._pending_sockets):
            sock.disconnectFromServer()
            sock.deleteLater()
        self._pending_sockets.clear()
        if self._server is not None:
            self._server.close()
            self._server.deleteLater()
            self._server = None
            QLocalServer.removeServer(self._server_name)
