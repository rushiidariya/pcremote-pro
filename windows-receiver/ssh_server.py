"""
Embedded SSH server for R Control (paramiko, pure Python).

Off by default. When enabled from the R Control desktop UI it listens on
port 2222 (configurable) and gives:
  - password auth (generated password stored in %APPDATA%/RControl/config.json,
    shown only in the local desktop UI, regenerable)
  - optional public-key auth via %APPDATA%/RControl/authorized_keys
  - interactive shell + exec commands (PowerShell/cmd on Windows, /bin/sh else)
  - SFTP file access rooted at the user's home directory

No admin rights or Windows OpenSSH install needed. Host key is generated
once and persisted at %APPDATA%/RControl/ssh_host_key.
"""

from __future__ import annotations

import getpass
import os
import platform
import secrets
import socket
import string
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Optional

try:
    import paramiko
except Exception:  # paramiko missing -> feature reports unavailable
    paramiko = None  # type: ignore

DEFAULT_PORT = 2222


def generate_password(length: int = 16) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def default_username() -> str:
    return os.environ.get("USERNAME") or getpass.getuser() or "rcontrol"


class _SFTPHandle(paramiko.SFTPHandle):  # type: ignore[misc]
    def __init__(self, file_obj, flags=0):
        super().__init__(flags)
        self._file = file_obj

    def read(self, offset, length):
        self._file.seek(offset)
        return self._file.read(length)

    def write(self, offset, data):
        self._file.seek(offset)
        self._file.write(data)
        self._file.flush()
        return paramiko.SFTP_OK

    def close(self):
        try:
            self._file.close()
        except Exception:
            pass

    def stat(self):
        return paramiko.SFTPAttributes.from_stat(os.fstat(self._file.fileno()))


class _SFTPInterface(paramiko.SFTPServerInterface):  # type: ignore[misc]
    """SFTP rooted (jailed) at the user's home directory."""

    def __init__(self, server, root: Optional[Path] = None, *args, **kwargs):
        super().__init__(server, *args, **kwargs)
        self.root = (root or Path.home()).resolve()

    def _resolve(self, path: str) -> Path:
        rel = path.lstrip("/\\")
        target = (self.root / rel).resolve()
        if target != self.root and self.root not in target.parents:
            raise PermissionError("path outside home directory")
        return target

    def list_folder(self, path):
        try:
            target = self._resolve(path)
            out = []
            for entry in sorted(target.iterdir(), key=lambda p: p.name.lower()):
                attr = paramiko.SFTPAttributes.from_stat(entry.stat())
                attr.filename = entry.name
                out.append(attr)
            return out
        except Exception as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno or 2)

    def stat(self, path):
        try:
            return paramiko.SFTPAttributes.from_stat(self._resolve(path).stat())
        except Exception as exc:
            return paramiko.SFTPServer.convert_errno(getattr(exc, "errno", 2) or 2)

    def lstat(self, path):
        return self.stat(path)

    def open(self, path, flags, attr):
        try:
            target = self._resolve(path)
            if flags & os.O_WRONLY or flags & os.O_RDWR:
                mode = "r+b" if flags & os.O_RDWR and target.exists() else "w+b"
                if flags & os.O_APPEND:
                    mode = "a+b"
            else:
                mode = "rb"
            return _SFTPHandle(open(target, mode), flags)
        except Exception as exc:
            return paramiko.SFTPServer.convert_errno(getattr(exc, "errno", 2) or 2)

    def remove(self, path):
        try:
            self._resolve(path).unlink()
            return paramiko.SFTP_OK
        except Exception as exc:
            return paramiko.SFTPServer.convert_errno(getattr(exc, "errno", 2) or 2)

    def rename(self, oldpath, newpath):
        try:
            self._resolve(oldpath).rename(self._resolve(newpath))
            return paramiko.SFTP_OK
        except Exception as exc:
            return paramiko.SFTPServer.convert_errno(getattr(exc, "errno", 2) or 2)

    def mkdir(self, path, attr):
        try:
            self._resolve(path).mkdir(parents=True, exist_ok=False)
            return paramiko.SFTP_OK
        except Exception as exc:
            return paramiko.SFTPServer.convert_errno(getattr(exc, "errno", 2) or 2)

    def rmdir(self, path):
        try:
            self._resolve(path).rmdir()
            return paramiko.SFTP_OK
        except Exception as exc:
            return paramiko.SFTPServer.convert_errno(getattr(exc, "errno", 2) or 2)

    def chattr(self, path, attr):
        return paramiko.SFTP_OK


class _ServerInterface(paramiko.ServerInterface):  # type: ignore[misc]
    def __init__(self, manager: "SSHServerManager", client_addr):
        self.manager = manager
        self.client_addr = client_addr
        self.pty_size = (80, 24)
        # per-channel state: chanid -> {"event": Event, "command": str|None, "sftp": bool}
        self.channels: Dict[int, Dict[str, Any]] = {}

    def _chan(self, channel) -> Dict[str, Any]:
        return self.channels.setdefault(
            channel.get_id(), {"event": threading.Event(), "command": None, "sftp": False}
        )

    # --- auth ---
    def check_auth_password(self, username, password):
        cfg = self.manager.ssh_config()
        ok = (
            secrets.compare_digest(username, cfg["username"])
            and bool(cfg["password"])
            and secrets.compare_digest(password, cfg["password"])
        )
        self.manager.log(
            f"SSH password auth {'ok' if ok else 'FAILED'} user={username} from={self.client_addr}"
        )
        return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    def check_auth_publickey(self, username, key):
        cfg = self.manager.ssh_config()
        if username != cfg["username"]:
            return paramiko.AUTH_FAILED
        for allowed in self.manager.authorized_keys():
            if key.get_name() == allowed.get_name() and key.asbytes() == allowed.asbytes():
                self.manager.log(f"SSH publickey auth ok user={username} from={self.client_addr}")
                return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return "publickey,password"

    # --- channels ---
    def check_channel_request(self, kind, chanid):
        if kind == "session":
            return paramiko.OPEN_SUCCEEDED
        return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_pty_request(self, channel, term, width, height, pixelwidth, pixelheight, modes):
        self.pty_size = (width or 80, height or 24)
        return True

    def check_channel_window_change_request(self, channel, width, height, pixelwidth, pixelheight):
        self.pty_size = (width or 80, height or 24)
        return True

    def check_channel_shell_request(self, channel):
        self._chan(channel)["event"].set()
        return True

    def check_channel_exec_request(self, channel, command):
        state = self._chan(channel)
        state["command"] = command.decode("utf-8", "replace")
        state["event"].set()
        return True

    def check_channel_subsystem_request(self, channel, name):
        if name == "sftp":
            state = self._chan(channel)
            state["sftp"] = True
            state["event"].set()
            return super().check_channel_subsystem_request(channel, name)
        return False


def _shell_argv() -> list:
    if platform.system() == "Windows":
        # PowerShell gives a familiar prompt; fall back to cmd.exe.
        return ["powershell.exe", "-NoLogo", "-NoProfile"]
    return ["/bin/sh", "-i"]


def _exec_argv(command: str) -> list:
    if platform.system() == "Windows":
        return ["powershell.exe", "-NoLogo", "-NoProfile", "-Command", command]
    return ["/bin/sh", "-c", command]


class SSHServerManager:
    """Owns config access + listener thread. Safe to construct always."""

    def __init__(
        self,
        config: Dict[str, Any],
        app_data_dir: Path,
        save_config: Callable[[Dict[str, Any]], None],
        logger=None,
    ):
        self.config = config
        self.app_data_dir = Path(app_data_dir)
        self._save = save_config
        self.logger = logger
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._lock = threading.Lock()
        self.last_error = ""

    # --- config ---
    def ssh_config(self) -> Dict[str, Any]:
        cfg = self.config.setdefault("ssh", {})
        cfg.setdefault("enabled", False)
        cfg.setdefault("port", DEFAULT_PORT)
        if not cfg.get("username"):
            cfg["username"] = default_username()
        if not cfg.get("password"):
            cfg["password"] = generate_password()
            self._save(self.config)
        return cfg

    def log(self, msg: str) -> None:
        if self.logger:
            self.logger.info(msg)

    def authorized_keys(self):
        keys = []
        path = self.app_data_dir / "authorized_keys"
        if paramiko is None or not path.exists():
            return keys
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            try:
                import base64

                blob = base64.b64decode(parts[1])
                key_cls = {
                    "ssh-rsa": paramiko.RSAKey,
                    "ssh-ed25519": paramiko.Ed25519Key,
                    "ecdsa-sha2-nistp256": paramiko.ECDSAKey,
                    "ecdsa-sha2-nistp384": paramiko.ECDSAKey,
                    "ecdsa-sha2-nistp521": paramiko.ECDSAKey,
                }.get(parts[0])
                if key_cls:
                    keys.append(key_cls(data=blob))
            except Exception:
                continue
        return keys

    def _host_key(self):
        path = self.app_data_dir / "ssh_host_key"
        if path.exists():
            return paramiko.RSAKey(filename=str(path))
        key = paramiko.RSAKey.generate(3072)
        key.write_private_key_file(str(path))
        try:
            os.chmod(path, 0o600)
        except Exception:
            pass
        self.log("SSH host key generated")
        return key

    # --- lifecycle ---
    @property
    def running(self) -> bool:
        return self._running

    def status(self, local_ip: str = "") -> Dict[str, Any]:
        cfg = self.ssh_config()
        return {
            "available": paramiko is not None,
            "enabled": bool(cfg["enabled"]),
            "running": self._running,
            "port": int(cfg["port"]),
            "username": cfg["username"],
            "password": cfg["password"],
            "host": local_ip,
            "connect_command": f"ssh {cfg['username']}@{local_ip or '<pc-ip>'} -p {int(cfg['port'])}",
            "authorized_keys_count": len(self.authorized_keys()),
            "last_error": self.last_error,
        }

    def start(self) -> Dict[str, Any]:
        with self._lock:
            if paramiko is None:
                self.last_error = "paramiko is not installed in this build"
                return {"ok": False, "message": self.last_error}
            if self._running:
                return {"ok": True, "message": "SSH server already running"}
            cfg = self.ssh_config()
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("0.0.0.0", int(cfg["port"])))
                sock.listen(20)
                sock.settimeout(1.0)
            except Exception as exc:
                self.last_error = f"Could not listen on port {cfg['port']}: {exc}"
                self.log(self.last_error)
                return {"ok": False, "message": self.last_error}
            self._sock = sock
            self._running = True
            self.last_error = ""
            cfg["enabled"] = True
            self._save(self.config)
            self._thread = threading.Thread(target=self._accept_loop, daemon=True, name="rcontrol-ssh")
            self._thread.start()
            self.log(f"SSH server listening on 0.0.0.0:{cfg['port']}")
            return {"ok": True, "message": f"SSH server on port {cfg['port']}"}

    def stop(self) -> Dict[str, Any]:
        with self._lock:
            self._running = False
            cfg = self.ssh_config()
            cfg["enabled"] = False
            self._save(self.config)
            if self._sock is not None:
                try:
                    self._sock.close()
                except Exception:
                    pass
                self._sock = None
            self.log("SSH server stopped")
            return {"ok": True, "message": "SSH server stopped"}

    def regenerate_password(self) -> str:
        cfg = self.ssh_config()
        cfg["password"] = generate_password()
        self._save(self.config)
        self.log("SSH password regenerated")
        return cfg["password"]

    def maybe_autostart(self) -> None:
        if self.ssh_config().get("enabled"):
            self.start()

    # --- connection handling ---
    def _accept_loop(self) -> None:
        host_key = self._host_key()
        while self._running and self._sock is not None:
            try:
                client, addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(
                target=self._handle_client, args=(client, addr, host_key), daemon=True
            ).start()

    def _handle_client(self, client: socket.socket, addr, host_key) -> None:
        transport = paramiko.Transport(client)
        transport.add_server_key(host_key)
        transport.set_subsystem_handler("sftp", paramiko.SFTPServer, _SFTPInterface)
        iface = _ServerInterface(self, addr[0])
        try:
            transport.start_server(server=iface)
        except Exception as exc:
            self.log(f"SSH handshake failed from {addr[0]}: {exc}")
            transport.close()
            return
        self.log(f"SSH connection from {addr[0]}")
        while transport.is_active():
            channel = transport.accept(1.0)
            if channel is None:
                continue
            threading.Thread(
                target=self._handle_channel, args=(channel, iface), daemon=True
            ).start()
        transport.close()

    def _handle_channel(self, channel, iface: _ServerInterface) -> None:
        state = iface._chan(channel)
        state["event"].wait(10)
        # SFTP subsystem channels are handled by paramiko itself.
        if state["sftp"]:
            return
        command = state["command"]
        argv = _exec_argv(command) if command else _shell_argv()
        self.log(f"SSH {'exec: ' + command if command else 'interactive shell'}")
        creationflags = 0
        if platform.system() == "Windows":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                cwd=str(Path.home()),
                creationflags=creationflags,
            )
        except Exception as exc:
            channel.send(f"Failed to start shell: {exc}\r\n".encode())
            channel.send_exit_status(1)
            channel.close()
            return

        def pump_out():
            try:
                while True:
                    data = proc.stdout.read1(4096) if hasattr(proc.stdout, "read1") else proc.stdout.read(4096)
                    if not data:
                        break
                    channel.sendall(data)
            except Exception:
                pass

        out_thread = threading.Thread(target=pump_out, daemon=True)
        out_thread.start()

        def pump_in():
            try:
                while True:
                    data = channel.recv(4096)
                    if not data:
                        break
                    if proc.stdin:
                        proc.stdin.write(data)
                        proc.stdin.flush()
            except Exception:
                pass
            try:
                if proc.stdin:
                    proc.stdin.close()
            except Exception:
                pass

        in_thread = threading.Thread(target=pump_in, daemon=True)
        in_thread.start()
        # Exec commands finish on their own; interactive shells finish when
        # the client disconnects (pump_in closes stdin) or the user exits.
        proc.wait()
        out_thread.join(timeout=2)
        try:
            channel.send_exit_status(proc.returncode or 0)
        except Exception:
            pass
        channel.close()
