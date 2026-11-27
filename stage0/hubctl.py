"""Start, stop and talk to the stage-0 hub; reset and query its database.

Everything goes through scripts/stage0_env.sh, which only ever points at the
`asenix-stage0-pg` container on port 55440. Resetting the simulation
database additionally requires the URL's database to be exactly
`asenix_stage0` and its port exactly 55440. Database reads go through
`docker exec` into that one container.
"""

import json
import os
import signal
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WRAPPER = os.path.join(ROOT, "scripts", "stage0_env.sh")
HUB_BINARY = os.path.join(ROOT, "target", "release", "asenix-server")
CONTAINER = "asenix-stage0-pg"
SIM_DB = "asenix_stage0"
SIM_PORT = 55440


class HubError(RuntimeError):
    pass


def wrapper_env():
    """The environment the wrapper exports for the simulation target."""
    env = dict(os.environ, STAGE0_TARGET="sim")
    out = subprocess.run([WRAPPER, "env"], env=env, capture_output=True, text=True, check=True).stdout
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def check_sim_database(env):
    url = urllib.parse.urlparse(env["DATABASE_URL"])
    db = url.path.lstrip("/")
    if url.port != SIM_PORT or db != SIM_DB:
        raise HubError(f"refusing: simulation database must be {SIM_DB} on port {SIM_PORT}, got {db} on {url.port}")
    return db


def psql(sql, db=SIM_DB):
    """Run one SQL statement in the stage-0 container; rows as lists of strings."""
    if db not in (SIM_DB,):
        raise HubError(f"refusing to query database {db!r}")
    out = subprocess.run(
        ["docker", "exec", "-i", CONTAINER, "psql", "-U", "asenix", "-d", db,
         "-v", "ON_ERROR_STOP=1", "-At", "-F", "\t", "-c", sql],
        capture_output=True, text=True,
    )
    if out.returncode != 0:
        raise HubError(f"psql failed: {out.stderr.strip()}")
    return [line.split("\t") for line in out.stdout.splitlines() if line]


def reset_sim_database():
    """Empty every table in the simulation database except the migration log."""
    check_sim_database(wrapper_env())
    tables = [r[0] for r in psql(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename <> '_sqlx_migrations'")]
    if tables:
        psql("TRUNCATE TABLE " + ", ".join(f'"{t}"' for t in tables) + " CASCADE")
    return tables


def port_in_use(port, host="127.0.0.1"):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


class HubProcess:
    """A hub started through the wrapper with a given config file."""

    def __init__(self, config_path, log_path):
        self.config_path = config_path
        self.log_path = log_path
        self.proc = None
        self.env = wrapper_env()
        check_sim_database(self.env)
        self.url = self.env["ASENIX_HUB_URL"]

    def start(self, timeout=180):
        if not os.path.exists(HUB_BINARY):
            raise HubError(f"{HUB_BINARY} not built; run: scripts/stage0_env.sh cargo build --release --bin asenix-server")
        port = urllib.parse.urlparse(self.url).port
        if port_in_use(port):
            raise HubError(f"something is already listening on port {port}")
        log = open(self.log_path, "a")
        env = dict(os.environ, STAGE0_TARGET="sim", RUST_LOG=os.environ.get("RUST_LOG", "asenix=info"))
        self.proc = subprocess.Popen(
            [WRAPPER, HUB_BINARY, "--config", self.config_path],
            env=env, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT,
        )
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise HubError(f"hub exited with {self.proc.returncode}; see {self.log_path}")
            try:
                with urllib.request.urlopen(self.url + "/health", timeout=2) as r:
                    if r.status == 200:
                        return self
            except (urllib.error.URLError, ConnectionError, OSError):
                pass
            time.sleep(0.5)
        self.stop()
        raise HubError("hub did not become healthy in time")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGINT)
            try:
                self.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()


class HubClient:
    """HTTP access to a running hub."""

    def __init__(self, url, owner_secret):
        self.url = url.rstrip("/")
        self.token = self._request("POST", "/admin/login", {"secret": owner_secret})["token"]

    def _request(self, method, path, body=None, token=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method=method)
        req.add_header("content-type", "application/json")
        if token:
            req.add_header("authorization", "Bearer " + token)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            raise HubError(f"{method} {path} -> {e.code}: {e.read().decode(errors='replace')}") from None
        return json.loads(raw) if raw else None

    def get(self, path):
        return self._request("GET", path)

    def owner_post(self, path, body):
        return self._request("POST", path, body, self.token)

    def owner_put(self, path, body):
        return self._request("PUT", path, body, self.token)

    def rpc(self, method, params):
        out = self._request("POST", "/rpc", {"jsonrpc": "2.0", "method": method, "params": params, "id": 1})
        if out.get("error"):
            raise HubError(f"rpc {method}: {out['error']}")
        return out["result"]

    def register(self, name):
        r = self.rpc("register", {"agent_name": name})
        return r["agent_id"], r["api_token"]

    def atoms(self, project_id):
        return self.get(f"/projects/{project_id}/atoms")

    def wait_settled(self, project_id, timeout=180, poll=0.1):
        """Block until the project reports nothing pending; return the dump.
        Polls slowly enough to stay under the hub's 1000/min per-IP limit."""
        deadline = time.time() + timeout
        while True:
            state = self.atoms(project_id)
            if state["pending"] == 0:
                return state
            if time.time() > deadline:
                raise HubError(f"project {project_id} still has {state['pending']} pending atoms")
            time.sleep(poll)
