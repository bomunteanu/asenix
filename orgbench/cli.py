"""The commands. Run from the repository root as `python3 -m orgbench COMMAND`; see README.md."""
import argparse
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from . import agents, children, sandbox
from .organizations import ORGANIZATIONS
from .report import report
from .runner import run_colony
from .organization import Budget
from .task import Task
from .tasks import TASKS

WORLDS = os.path.join("results", "orgbench", "worlds")
SELFTEST = os.path.join("results", "orgbench", "selftest")
WORK = os.path.join(tempfile.gettempdir(), "orgbench-agents")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m orgbench", description="A benchmark for ways of organizing research agents.")
    sub = ap.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="check Docker, the sandbox image, the claude CLI's sign-in and the worlds")

    p = sub.add_parser("worlds", help="build a new world from a seed, or convert existing ones")
    p.add_argument("task", choices=sorted(TASKS))
    how = p.add_mutually_exclusive_group(required=True)
    how.add_argument("--seed", type=int, help="build the world of this seed (slow: the workshop takes about 25 minutes)")
    how.add_argument("--convert", metavar="SRC", help="convert the prototype's worlds from SRC (for the workshop: results/sched)")
    p.add_argument("--out", default=WORLDS, help=f"worlds folder (default {WORLDS})")

    p = sub.add_parser("run", help="run colonies, or resume them by running the same command again")
    p.add_argument("--task", required=True, choices=sorted(TASKS))
    p.add_argument("--orgs", default="all", help="comma-separated organizations, or all: " + ",".join(ORGANIZATIONS))
    p.add_argument("--worlds", default="all", help="comma-separated world names, or all")
    p.add_argument("--agent", required=True, choices=("scripted", "claude"),
                   help="scripted: the task's free stand-in; claude: real Claude Code sessions (spends usage)")
    p.add_argument("--model", default="claude-sonnet-5-5", help="model for --agent claude")
    p.add_argument("--out", required=True, help="run folder, under results/orgbench/")
    p.add_argument("--work", default=WORK, help=f"where agent folders go; must be outside any repository (default {WORK})")
    p.add_argument("--parallel", type=int, default=4, help="colonies running at once (default 4)")
    p.add_argument("--sessions", type=int, default=Budget().sessions,
                   help=f"session units per colony (default {Budget().sessions}; the benchmark's own comparisons use the default)")
    p.add_argument("--worlds-dir", default=WORLDS)
    p.add_argument("--division", type=int, default=1, help="seed of the division of the map, for organizations that divide it")

    p = sub.add_parser("report", help="print both scores, the paired comparison and process measures of a run")
    p.add_argument("run", help="run folder")

    p = sub.add_parser("calibrate", help="scripted efforts on fresh worlds of a task, to set its difficulty (no agents)")
    p.add_argument("task", choices=sorted(TASKS))
    p.add_argument("--seeds", type=int, default=10, help="worlds of seeds 1 to N (default 10)")

    p = sub.add_parser("selftest", help="containment checks of a task's sandbox (no agents, no tokens)")
    p.add_argument("--task", default="workshop", choices=sorted(TASKS))
    p.add_argument("--world", help="world to use (default: the first)")
    p.add_argument("--worlds-dir", default=WORLDS)

    args = ap.parse_args(argv)
    return {"doctor": doctor, "worlds": worlds, "run": run, "report": lambda a: print(report(a.run), end=""),
            "calibrate": calibrate, "selftest": selftest}[args.command](args)


def doctor(args):
    """One line per check; exit status 1 if any failed."""
    ok, out = _ask(["docker", "version", "--format", "{{.Server.Version}}"])
    checks = [("Docker is running", ok, out[:200])]
    ok, out = _ask(["docker", "image", "inspect", sandbox.IMAGE, "--format", "{{.Id}}"])
    checks.append((f"the sandbox image {sandbox.IMAGE} is present", ok,
                   out[:19] if ok else f"missing: run `docker pull {sandbox.IMAGE}` yourself"))
    ok, out = _ask(["claude", "auth", "status"], env=agents.clean_env())    # the environment real sessions get
    try:
        status = json.loads(out) if ok else {}
    except ValueError:
        status = {}
    checks.append(("the claude CLI is signed in (needed only for --agent claude)", bool(status.get("loggedIn")),
                   " ".join(str(status.get(k, "")) for k in ("authMethod", "apiProvider")).strip() or out[:200]))
    for name in sorted(TASKS):
        found = _world_names(WORLDS, name)
        checks.append((f"worlds for {name} in {WORLDS}", bool(found), ", ".join(found) or "none: see the worlds command"))
    for check, ok, detail in checks:
        print(f"{'ok  ' if ok else 'FAIL'}  {check}: {detail}")
    return 0 if all(ok for _, ok, _ in checks) else 1


def worlds(args):
    task = TASKS[args.task]()
    folder = os.path.join(args.out, task.name)
    os.makedirs(folder, exist_ok=True)
    if args.convert:
        if not hasattr(task, "convert"):
            sys.exit(f"{task.name} has no worlds to convert")
        made = task.convert(args.convert)
    elif task.slow_world:
        name = f"seed{args.seed}"
        try:
            made = [(name, task.build_world(args.seed, cache=os.path.join(folder, f"{name}.cache"),
                                            log=lambda line: print(line, flush=True)))]
        except KeyboardInterrupt:
            print("interrupted: run the same command again to resume", file=sys.stderr)
            return 130
        finally:
            children.stop_all()                     # nothing the build started outlives it
    else:
        made = [(f"seed{args.seed}", task.build_world(args.seed))]
    for name, world in made:
        path = os.path.join(folder, f"{name}.json")
        with open(path, "w") as f:
            json.dump(world, f)
        print(f"{path}: seed {world['seed']}, " + ", ".join(f"{k} {len(v)}" for k, v in world["sets"].items())
              + (", FAKE measurements" if world.get("fake") else ""))
    return 0


def run(args):
    task = TASKS[args.task]()
    orgs = list(ORGANIZATIONS) if args.orgs == "all" else args.orgs.split(",")
    names = _world_names(args.worlds_dir, task.name) if args.worlds == "all" else args.worlds.split(",")
    unknown = [o for o in orgs if o not in ORGANIZATIONS]
    if unknown:
        sys.exit(f"unknown organization(s): {', '.join(unknown)}")
    budget = Budget(sessions=args.sessions)
    dividing = [o for o in orgs if ORGANIZATIONS[o]().divides(budget)]
    if dividing and type(task).division is Task.division:          # the task has no map to divide
        if args.orgs != "all":
            sys.exit(f"{task.name} has no map to divide, and these organizations divide it: {', '.join(dividing)}")
        print(f"leaving out {', '.join(dividing)}: {task.name} has no map to divide")
        orgs = [o for o in orgs if o not in dividing]
    if not names:
        sys.exit(f"no worlds for {task.name} in {args.worlds_dir}")
    work = os.path.abspath(args.work)
    repo = _inside_repository(work)
    if repo:
        sys.exit(f"--work {work} is inside {repo}; agent folders must live outside any repository")
    agent = agents.ScriptedAgent(task.fake_agent) if args.agent == "scripted" else agents.ClaudeAgent(args.model)
    loaded = {}
    for name in names:
        with open(os.path.join(args.worlds_dir, task.name, f"{name}.json")) as f:
            loaded[name] = json.load(f)
    fake = [name for name in names if loaded[name].get("fake")]
    if args.agent == "claude" and (task.fake or fake):
        sys.exit("refusing to run real agents on fake measurements: "
                 + (f"world(s) {', '.join(fake)} were built with them" if fake else f"{task.name}'s fake switch is on"))
    mixed = [name for name in names if bool(loaded[name].get("fake")) != task.fake]
    if mixed:
        sys.exit(f"world(s) {', '.join(mixed)} were built with {'real' if task.fake else 'fake'} measurements, and this "
                 f"run would make {'fake' if task.fake else 'real'} ones; a world and its run must agree")
    out = os.path.abspath(args.out)
    tag = os.path.basename(out) + "-" + hashlib.sha256(out.encode()).hexdigest()[:6]     # two runs never share agent folders
    jobs = [(name, org) for name in names for org in orgs]

    def colony(job):
        name, org = job
        return run_colony(task, ORGANIZATIONS[org](), name, loaded[name], agent,
                          os.path.join(args.out, task.name, org, name), os.path.join(work, tag, f"{task.name}-{org}-{name}"),
                          budget=budget, log=lambda line: print(line, flush=True), division=args.division)

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    pool = ThreadPoolExecutor(max(1, args.parallel))
    try:
        for (name, org), end in zip(jobs, pool.map(colony, jobs)):
            print(f"done {task.name}/{org}/{name}: delivered {end['delivered']}, best produced {end['best_produced']}", flush=True)
    except KeyboardInterrupt:
        print("interrupted: run the same command again to resume", file=sys.stderr)
        return 130
    finally:
        children.stop_all()
        pool.shutdown(wait=False, cancel_futures=True)
    print(report(args.out), end="")
    return 0


def calibrate(args):
    task = TASKS[args.task]()
    if not hasattr(task, "calibrate"):
        sys.exit(f"{task.name} has no calibration")
    print(task.calibrate(args.seeds))
    return 0


def selftest(args):
    task = TASKS[args.task]()
    if not hasattr(task, "selftest"):
        sys.exit(f"{task.name} has no self-test")
    names = [args.world] if args.world else _world_names(args.worlds_dir, task.name)[:1]
    if not names:
        sys.exit(f"no worlds for {task.name} in {args.worlds_dir}: see the worlds command")
    with open(os.path.join(args.worlds_dir, task.name, f"{names[0]}.json")) as f:
        world = json.load(f)
    scratch = os.path.join(SELFTEST, task.name)
    checks = task.selftest(world, scratch)
    for check, ok, detail in checks:
        print(f"{'ok  ' if ok else 'FAIL'}  {check}: {detail}")
    return 0 if all(ok for _, ok, _ in checks) else 1


def _ask(cmd, env=None):
    """(succeeded, what it printed) for a quick command."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    return p.returncode == 0, (p.stdout if p.returncode == 0 else p.stderr or p.stdout).strip()


def _world_names(folder, task):
    path = os.path.join(folder, task)
    return sorted(f[:-5] for f in os.listdir(path) if f.endswith(".json")) if os.path.isdir(path) else []


def _inside_repository(path):
    """The nearest folder at or above `path` that holds a repository or a CLAUDE.md, or None."""
    while True:
        if any(os.path.exists(os.path.join(path, m)) for m in (".git", "CLAUDE.md")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent
