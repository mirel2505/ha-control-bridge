"""Startup: read options, drop privileges, then run local and optional remote listeners."""
import json
import os
import pwd
import signal
import stat
import threading
from pathlib import Path

import bridge
import yaml_broker
import yaml_editor
import managed_files
import config_editor
import pairing
from bridge_actions import PLANS
from system_journal import Journal
from bridge import Handler, Server
from mcp_server import RemoteServer, PORT, validate_settings
from tailscale_provider import DedicatedNode, TunnelError, STATE_DIR, node_host

OPTIONS = Path("/data/options.json")
SYSTEM_DIR = Path("/data/ha-control-system-journal")


def read_options():
    try:
        with os.fdopen(os.open(OPTIONS, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
            raw = stream.read(131073)
        if len(raw) > 131072:
            return {}
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError):
        return {}


def managed(raw):
    return raw.get("remote_provider") == "tailscale" and raw.get("tailscale_managed") is True


def prepare_and_drop(raw):
    # Root is used only before opening listeners. Never recursively chown /data.
    if os.getuid() != 0:
        return
    user = pwd.getpwnam("bridge")
    if managed(raw):
        try:
            STATE_DIR.mkdir(mode=0o700)
            os.chown(STATE_DIR, user.pw_uid, user.pw_gid, follow_symlinks=False)
        except FileExistsError:
            pass
        meta = STATE_DIR.lstat()
        if (not stat.S_ISDIR(meta.st_mode) or meta.st_uid != user.pw_uid
                or meta.st_gid != user.pw_gid or meta.st_mode & 0o077):
            raise RuntimeError("UNSAFE_TAILSCALE_STATE_DIRECTORY")
    if raw.get("remote_writes_enabled") is True and raw.get("remote_yaml_write_files"):
        backup_dir=Path("/data/ha-control-yaml-backups")
        try:
            backup_dir.mkdir(mode=0o700)
            os.chown(backup_dir,user.pw_uid,user.pw_gid,follow_symlinks=False)
        except FileExistsError:
            pass
        meta=backup_dir.lstat()
        if not stat.S_ISDIR(meta.st_mode) or meta.st_uid!=user.pw_uid or meta.st_gid!=user.pw_gid or meta.st_mode&0o077:
            raise RuntimeError("UNSAFE_YAML_BACKUP_DIRECTORY")
    if (raw.get("remote_enabled") is True and raw.get("remote_writes_enabled") is True
            and raw.get("remote_managed_files_enabled") is True
            and raw.get("remote_write_scope")=="approved"
            and raw.get("remote_extended_read") is True and raw.get("remote_read_scope")=="all"):
        try:managed_files.initialize_workspace(user.pw_uid,user.pw_gid)
        except (OSError,bridge.BridgeError):
            raw["remote_managed_files_enabled"]=False
            print("Bridge managed workspace: MANAGED_DIRECTORY_UNSAFE",flush=True)
    if raw.get("remote_config_writes_enabled") is True and raw.get("remote_writes_enabled") is True and raw.get("remote_write_scope")=="approved" and raw.get("remote_read_scope")=="all":
        p=config_editor.BACKUPS
        try:
            try:
                p.mkdir(mode=0o700)
                os.chown(p,user.pw_uid,user.pw_gid,follow_symlinks=False)
            except FileExistsError:pass
            meta=p.lstat()
            if not stat.S_ISDIR(meta.st_mode) or meta.st_uid!=user.pw_uid or meta.st_gid!=user.pw_gid or stat.S_IMODE(meta.st_mode)!=0o700:
                raise RuntimeError("UNSAFE_CONFIG_BACKUP_DIRECTORY")
        except (OSError,RuntimeError):
            raw["remote_config_writes_enabled"]=False
            print("Bridge config backup directory unavailable",flush=True)
    if raw.get("remote_writes_enabled") is True or raw.get("remote_system_writes_enabled") is True or SYSTEM_DIR.exists() or SYSTEM_DIR.is_symlink():
        try:
            try:
                SYSTEM_DIR.mkdir(mode=0o700)
                os.chown(SYSTEM_DIR,user.pw_uid,user.pw_gid,follow_symlinks=False)
            except FileExistsError:pass
            meta=SYSTEM_DIR.lstat()
            if not stat.S_ISDIR(meta.st_mode) or meta.st_uid!=user.pw_uid or meta.st_gid!=user.pw_gid or stat.S_IMODE(meta.st_mode)!=0o700:
                raise RuntimeError("UNSAFE_SYSTEM_JOURNAL_DIRECTORY")
        except (OSError,RuntimeError):
            raw["remote_system_writes_enabled"]=False
            raw["remote_writes_enabled"]=False
            print("Bridge system journal unsafe; remote writes disabled",flush=True)
    try:
        from panel_state import initialize
        initialize(user.pw_uid,user.pw_gid)
    except (OSError,bridge.BridgeError):
        print("Bridge local diagnostics store unavailable",flush=True)
    try:
        from ssh_identity import initialize as initialize_ssh_identity
        initialize_ssh_identity(user.pw_uid,user.pw_gid)
    except (OSError,bridge.BridgeError):
        print("Bridge SSH identity store unavailable",flush=True)
    os.setgroups([])
    os.setgid(user.pw_gid)
    os.setuid(user.pw_uid)


def report(status, endpoint=""):
    bridge.REMOTE_STATUS = {"status": status, "endpoint": endpoint}


def resolve_managed_settings(raw, host):
    configured = raw.get("remote_host", "")
    if configured not in ("", host):
        return {"enabled": False, "reason": "TAILSCALE_HOST_MISMATCH"}
    return validate_settings(raw | {"remote_host": host})


def retryable_tunnel_error(code):
    # Authentication, policy, invalid configuration and identity changes require
    # local intervention. Retry only bounded transport failures.
    return code in {"TAILSCALE_DAEMON_UNAVAILABLE", "TAILSCALE_DAEMON_START_FAILED",
                    "TAILSCALE_STATUS_INVALID", "TAILSCALE_NOT_CONNECTED",
                    "TAILSCALE_CONNECTION_LOST"} or code.endswith(("_TIMEOUT", "_NETWORK_OR_SOCKET_ERROR"))


def run_remote(raw, stop, node_factory=DedicatedNode, server_factory=RemoteServer):
    pinned = dict(raw)
    delay = 5
    while not stop.is_set():
        retry = run_remote_once(pinned, stop, node_factory, server_factory)
        if not retry or not managed(pinned) or stop.is_set():
            return
        report("Temporary Tailscale failure; reconnecting automatically", bridge.REMOTE_STATUS["endpoint"])
        if stop.wait(delay):
            return
        delay = min(delay * 2, 60)


def run_remote_once(raw, stop, node_factory=DedicatedNode, server_factory=RemoteServer):
    node = remote = None
    public_requested = False
    stage = "INITIALIZE"
    endpoint = ""
    try:
        if managed(raw):
            report("Pairing dedicated Tailscale node")
            stage = "PAIR"
            node = node_factory(raw)
            host = node.start(stop)
            endpoint = "https://" + host + "/mcp"
            # A previously enabled Funnel may persist. Remove the dedicated route
            # while the new configuration is validated. There is no backend yet.
            stage = "RESET_FUNNEL"
            report("Checking dedicated Funnel configuration", endpoint)
            node.unpublish()
            if raw.get("remote_enabled") is not True:
                report("Paired; Funnel disabled", endpoint)
                stop.wait()
                return
            settings = resolve_managed_settings(raw, host)
            if settings["enabled"]:
                # Preserve the first authorized DNS identity across automatic retries.
                raw["remote_host"] = host
            bind = "127.0.0.1"
        else:
            endpoint = ""
            settings = validate_settings(raw)
            bind = "0.0.0.0"
        if not settings["enabled"]:
            report(settings["reason"], endpoint)
            stop.wait()
            return
        if stop.is_set():
            return
        stage = "BIND_MCP"
        remote = server_factory((bind, PORT), settings)
        threading.Thread(target=remote.serve_forever, daemon=True).start()
        if node:
            stage = "PUBLISH_FUNNEL"
            public_requested = True
            node.publish()
            report("Funnel command accepted; external verification pending", endpoint)
        else:
            report("MCP listening; trusted HTTPS proxy required",
                   "https://" + settings["host"] + "/mcp")
        pairing.activate(settings)
        while not stop.wait(15):
            if node:
                try:
                    if node_host(node.status()) != host:
                        raise TunnelError("TAILSCALE_HOST_CHANGED")
                except TunnelError as exc:
                    code = str(exc)
                    report(code if code == "TAILSCALE_HOST_CHANGED" else "TAILSCALE_CONNECTION_LOST", endpoint)
                    return retryable_tunnel_error(code)
    except TunnelError as exc:
        code = str(exc)
        if not code or len(code) > 100 or not all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_" for c in code):
            code = "TAILSCALE_UNKNOWN_ERROR"
        report(stage + ": " + code, endpoint)
        print("Bridge remote setup: " + stage + ": " + code, flush=True)
        return retryable_tunnel_error(code)
    except OSError:
        report(stage + ": REMOTE_IO_ERROR", endpoint)
        print("Bridge remote setup: " + stage + ": REMOTE_IO_ERROR", flush=True)
        return True
    finally:
        pairing.deactivate()
        if node and public_requested:
            try:
                node.unpublish()
            except TunnelError:
                pass
        if remote:
            remote.shutdown()
            remote.server_close()
        if node:
            node.close()


def main():
    raw = read_options()
    # Fork the bounded filesystem-only worker before dropping privileges.
    # No root listener is opened; the private socket is never exported.
    broker = yaml_broker.start(raw)
    yaml_editor.FILESYSTEM_BROKER = broker
    try:
        prepare_and_drop(raw)
    except BaseException:
        if broker:broker.close()
        raise
    if raw.get("remote_writes_enabled") is True or raw.get("remote_system_writes_enabled") is True or SYSTEM_DIR.exists() or SYSTEM_DIR.is_symlink():
        try:PLANS.attach_system_journal(Journal(SYSTEM_DIR))
        except (OSError,bridge.BridgeError,ValueError):
            raw["remote_system_writes_enabled"]=False
            raw["remote_writes_enabled"]=False
            print("Bridge system journal unavailable; remote writes disabled",flush=True)
    local = Server(("0.0.0.0", 8099), Handler)
    stop = threading.Event()
    worker = threading.Thread(target=run_remote, args=(raw, stop), daemon=True)
    worker.start()
    def terminate(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, terminate)
    try:
        local.serve_forever()
    finally:
        stop.set()
        local.server_close()
        worker.join(timeout=40)
        if broker:broker.close()


if __name__ == "__main__":
    main()
