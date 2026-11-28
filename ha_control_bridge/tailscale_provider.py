"""Dedicated optional userspace Tailscale node. No existing daemon is modified."""
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

HOSTNAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?\Z")
DNSNAME = re.compile(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.ts\.net\Z")
AUTHKEY = re.compile(r"tskey-auth-[A-Za-z0-9_-]{12,256}\Z")
STATE_DIR = Path("/data/bridge-tailscale")


class TunnelError(Exception):
    pass


def command_env():
    # Do not pass Home Assistant credentials to the transport subprocess.
    return {k: v for k, v in os.environ.items()
            if k in ("PATH", "HOME", "LANG", "TZ", "SSL_CERT_FILE", "SSL_CERT_DIR")}


def validate_node(raw):
    name = raw.get("tailscale_hostname", "ha-control-bridge")
    key = raw.get("tailscale_auth_key", "")
    if not isinstance(name, str) or not HOSTNAME.fullmatch(name):
        raise TunnelError("INVALID_TAILSCALE_HOSTNAME")
    if not isinstance(key, str) or (key and not AUTHKEY.fullmatch(key)):
        raise TunnelError("INVALID_TAILSCALE_AUTH_KEY")
    return name, key


def node_host(status):
    if not isinstance(status, dict) or status.get("BackendState") != "Running":
        raise TunnelError("TAILSCALE_NOT_CONNECTED")
    self_data = status.get("Self")
    name = self_data.get("DNSName", "") if isinstance(self_data, dict) else ""
    if not isinstance(name, str):
        raise TunnelError("TAILSCALE_DNS_UNAVAILABLE")
    name = name.lower().rstrip(".")
    if not DNSNAME.fullmatch(name):
        raise TunnelError("TAILSCALE_DNS_UNAVAILABLE")
    return name


class DedicatedNode:
    def __init__(self, raw, state_dir=STATE_DIR):
        self.name, self.key = validate_node(raw)
        self.state_dir = Path(state_dir)
        self.runtime = None
        self.proc = None
        self.socket = None

    def cli(self, *args, capture=False, timeout=25):
        try:
            result = subprocess.run(
                ["/usr/local/bin/tailscale", "--socket=" + str(self.socket), *args],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=timeout, check=True,
                env=command_env())
            return result.stdout if capture else None
        except (OSError, subprocess.SubprocessError):
            raise TunnelError("TAILSCALE_COMMAND_FAILED") from None

    def status(self):
        try:
            return json.loads(self.cli("status", "--json", capture=True, timeout=8))
        except (ValueError, TypeError):
            raise TunnelError("TAILSCALE_STATUS_INVALID") from None

    def start(self, stop):
        self.runtime = tempfile.TemporaryDirectory(prefix="bridge-ts-")
        self.socket = Path(self.runtime.name) / "tailscaled.sock"
        try:
            self.proc = subprocess.Popen(
                ["/usr/local/bin/tailscaled", "--tun=userspace-networking",
                 "--state=" + str(self.state_dir / "tailscaled.state"),
                 "--statedir=" + str(self.state_dir), "--socket=" + str(self.socket),
                 "--port=0"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, env=command_env())
        except OSError:
            raise TunnelError("TAILSCALE_DAEMON_START_FAILED") from None
        for _ in range(30):
            if stop.is_set() or self.proc.poll() is not None:
                raise TunnelError("TAILSCALE_DAEMON_UNAVAILABLE")
            if self.socket.exists():
                try:
                    status = self.status()
                    if isinstance(status, dict):
                        break
                except TunnelError:
                    pass
            stop.wait(0.5)
        else:
            raise TunnelError("TAILSCALE_DAEMON_UNAVAILABLE")
        try:
            return node_host(status)
        except TunnelError:
            if not self.key:
                raise TunnelError("TAILSCALE_PAIRING_REQUIRED") from None
        # A one-use auth key is read through a private temporary file, not argv.
        key_path = Path(self.runtime.name) / "auth-key"
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(self.key)
            self.cli("up", "--auth-key=file:" + str(key_path),
                     "--hostname=" + self.name, "--accept-dns=false",
                     "--accept-routes=false", "--timeout=20s", timeout=30)
        finally:
            key_path.unlink(missing_ok=True)
            self.key = ""
        return node_host(self.status())

    def publish(self):
        # Only the dedicated MCP listener is forwarded; never Ingress or HA.
        self.cli("funnel", "--bg", "--yes", "--https=443",
                 "http://127.0.0.1:8100", timeout=30)

    def unpublish(self):
        # Only this dedicated daemon/socket, never the existing HA Tailscale app.
        self.cli("funnel", "--https=443", "off", timeout=15)

    def close(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        if self.runtime:
            self.runtime.cleanup()
