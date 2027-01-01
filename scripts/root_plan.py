"""Compare local application roots without starting a build or contacting a provider."""

import argparse
from collections import ChainMap, deque
import json
import os
from pathlib import Path
import stat
import sys

SKIP = frozenset({
    "node_modules", "vendor", "dist", "out", "build", "target", "coverage", "venv",
    "bower_components", "obj", "bin", "pods", "__pycache__", "site-packages",
})
LOCKS = {
    "package-lock.json": "npm", "npm-shrinkwrap.json": "npm",
    "pnpm-lock.yaml": "pnpm", "yarn.lock": "Yarn", "bun.lock": "Bun", "bun.lockb": "Bun",
}
WORKSPACE = {"pnpm-workspace.yaml", "turbo.json", "nx.json", "lerna.json", "go.work"}
COMPOSE = {"compose.yml", "compose.yaml", "docker-compose.yml", "docker-compose.yaml"}
FRAMEWORKS = (
    ("next", "Next.js"), ("nuxt", "Nuxt"), ("@sveltejs/kit", "SvelteKit"),
    ("astro", "Astro"), ("expo", "Expo"), ("react-native", "React Native"),
    ("electron", "Electron"), ("react", "React"), ("vue", "Vue"), ("svelte", "Svelte"),
)
NODE_SERVERS = ("express", "fastify", "hono", "koa", "@nestjs/core")
MANIFEST_LIMIT = 2 * 1024 * 1024
MAX_FOLDERS = 4096
MAX_ENTRIES = 200_000


def linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def as_object(value):
    return value if isinstance(value, dict) else {}


def package(path):
    try:
        with path.open("rb") as source:
            raw = source.read(MANIFEST_LIMIT + 1)
        if len(raw) > MANIFEST_LIMIT:
            return {}, "package.json exceeds 2 MiB"
        value = json.loads(raw)
        if isinstance(value, dict):
            return value, ""
    except (OSError, RecursionError, ValueError):
        pass
    return {}, "package.json is unreadable or invalid"


def classify(path, files, folders, parent_locks):
    """Return only known markers and capability names, never script bodies or versions."""
    pkg, warning = package(path / "package.json") if "package.json" in files else ({}, "")
    prod = as_object(pkg.get("dependencies"))
    deps = ChainMap(prod, as_object(pkg.get("devDependencies")))
    commands = as_object(pkg.get("scripts"))
    scripts = [name for name in ("build", "start", "dev", "test")
               if isinstance(commands.get(name), str) and commands[name].strip()]
    here = sorted(LOCKS.keys() & files)
    locks = [(path, lock) for lock in here] if here else parent_locks
    workspace = sorted(WORKSPACE & files)
    if pkg.get("workspaces"):
        workspace.append("package.json workspaces")
    container = sorted(COMPOSE & files)
    docker = sorted(f for f in files if f == "Dockerfile" or f.startswith("Dockerfile."))
    signals = []
    stack = []
    roles = []

    def add(role, platform, marker):
        roles.append(role)
        stack.append(platform)
        signals.append(marker)

    frameworks = [(key, label) for key, label in FRAMEWORKS if key in deps]
    config = next((key for key in ("next.config.ts", "next.config.mjs", "next.config.js",
                                    "next.config.cjs") if key in files), None)
    if config or "next" in deps:
        add("Full stack", "Next.js", config or "next")
    elif frameworks:
        key, label = frameworks[0]
        if key in {"expo", "react-native", "electron"}:
            add("Device app", label, key)
        elif "index.html" in files or any(script in scripts for script in ("build", "start", "dev")):
            add("Web", label, key)
        else:
            add("Package", label, key)
    elif "vite" in deps and "index.html" in files:
        add("Web", "Vite", "vite + index.html")
    elif "index.html" in files and not container:
        add("Static", "HTML", "index.html")

    server = next((key for key in NODE_SERVERS if key in prod), None)
    if server and "Next.js" not in stack:
        add("Service", "Node.js", server)
    elif not roles and "package.json" in files and not workspace:
        add("Review" if warning or "start" in scripts else "Package", "JavaScript", "package.json")

    python = sorted({"requirements.txt", "pyproject.toml", "Pipfile"} & files)
    if python:
        entry = next((f for f in ("manage.py", "app.py", "main.py", "asgi.py", "wsgi.py")
                      if f in files), None)
        add("Service" if docker or entry in {"manage.py", "app.py", "asgi.py", "wsgi.py"} else "Review", "Python", python[0])
        if entry:
            signals.append(entry)
    if "go.mod" in files:
        add("Service" if docker or "main.go" in files or "cmd" in folders else "Review", "Go", "go.mod")
    if "Cargo.toml" in files:
        add("Service" if docker else "Review", "Rust", "Cargo.toml")
    java = sorted({"pom.xml", "build.gradle", "build.gradle.kts"} & files)
    if java:
        add("Service" if docker else "Review", "JVM", java[0])
    dotnet = sorted(f for f in files if f.endswith((".csproj", ".fsproj")))
    if dotnet:
        add("Service" if docker else "Review", ".NET", dotnet[0])
    if "Package.swift" in files:
        add("Review", "Swift", "Package.swift")
    if docker or container:
        stack.append("Docker")
        signals.extend(docker + container)
    if workspace:
        signals.extend(workspace)
    if not roles and not (docker or container or workspace):
        return None, locks
    if not roles:
        role = "Workspace" if workspace else "Container"
    elif len(roles) > 1:
        role = "Mixed"
    else:
        role = roles[0]
    if "package.json" not in files:
        visible_locks = []
    else:
        visible_locks = locks
    notes = []
    if warning:
        notes.append(warning)
    if role == "Mixed":
        notes.append("Several application types share this folder. Check build boundaries.")
    if len({LOCKS[f] for _, f in visible_locks}) > 1:
        notes.append("Multiple package managers have lockfiles at this level.")
    if workspace:
        notes.append("Check workspace membership before selecting a child.")
    if role == "Device app":
        notes.append("Confirm the target platform. A device app may need a separate release process.")
    if role == "Static":
        notes.append("Check whether this is a standalone site, an example or a template.")
    if role in {"Review", "Package", "Container"}:
        notes.append("Check the entry point and build output before choosing this folder.")
    return {
        "role": role, "stack": stack, "signals": signals, "scripts": scripts,
        "notes": notes, "lockfiles": visible_locks,
    }, locks


def inspect(root, depth=3):
    """Visit a bounded local checkout breadth first. Never follow nested links."""
    if not isinstance(depth, int) or not 0 <= depth <= 8:
        raise ValueError("depth must be between 0 and 8")
    root = Path(root).absolute()
    info = root.lstat()
    if linked(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError("choose a local directory that is not a link")
    pending = deque([(root, 0, [])])
    seen = entries = manifests = skipped = deeper = 0
    findings = []
    issues = []
    while pending:
        path, level, locks = pending.popleft()
        display = path.relative_to(root).as_posix()
        if seen >= MAX_FOLDERS:
            issues.append("Folder limit reached. Inspect a smaller subtree.")
            break
        seen += 1
        files, folders = set(), set()
        try:
            with os.scandir(path) as items:
                for entry in items:
                    entries += 1
                    if entries > MAX_ENTRIES:
                        issues.append("Entry limit reached. Inspect a smaller subtree.")
                        break
                    name = entry.name
                    if name.startswith(".") or name.casefold() in SKIP:
                        continue
                    if entry.is_symlink() or (os.name == "nt" and linked(entry.stat(follow_symlinks=False))):
                        skipped += 1
                    elif entry.is_dir(follow_symlinks=False):
                        folders.add(name)
                    elif entry.is_file(follow_symlinks=False):
                        files.add(name)
        except OSError:
            issues.append(f"{display} could not be inspected fully")
            continue
        if entries > MAX_ENTRIES:
            break
        manifests += int("package.json" in files)
        finding, child_locks = classify(path, files, folders, locks)
        if finding:
            finding["path"] = display
            finding["lockfiles"] = [(p / f).relative_to(root).as_posix() for p, f in finding["lockfiles"]]
            findings.append(finding)
        if level < depth:
            pending.extend((path / folder, level + 1, child_locks) for folder in sorted(folders))
        else:
            deeper += len(folders)

    return {
        "schema": 1, "depth": depth, "folders": seen, "manifests": manifests,
        "linksSkipped": skipped, "belowDepth": deeper, "issues": issues, "roots": findings,
    }


def render_text(report):
    lines = [f"{len(report['roots'])} candidate roots across {report['folders']} folders"]
    for row in report["roots"]:
        lines.extend(["", f"{row['path']}  [{row['role']}]  {', '.join(row['stack'])}",
                      "  Signals    " + ", ".join(row["signals"])])
        for label, key in [("Locks      ", "lockfiles"), ("Scripts    ", "scripts"), ("Review     ", "notes")]:
            if row[key]:
                lines.append("  " + label + ", ".join(row[key]))
    lines.extend(report["issues"])
    lines.append(f"Depth {report['depth']} · {report['belowDepth']} deeper folders · {report['linksSkipped']} links skipped")
    return "\n".join(lines)


def render_html(report):
    template = Path(__file__).with_name("root_plan.html").read_text(encoding="utf-8")
    data = json.dumps(report, separators=(",", ":")).replace("<", r"\u003c")
    return template.replace("<!--ROOTS-->", data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", default=".", help="one local checkout")
    parser.add_argument("--depth", type=int, default=3, help="levels below root, from 0 to 8")
    parser.add_argument("--format", choices=["text", "json", "html"], default="text")
    parser.add_argument("--output", type=Path, help="write a new file instead of standard output")
    args = parser.parse_args()
    try:
        report = inspect(args.root, args.depth)
        if args.format == "json":
            data = json.dumps(report, indent=2)
        elif args.format == "html":
            data = render_html(report)
        else:
            data = render_text(report)
        if args.output:
            with args.output.open("x", encoding="utf-8", newline="\n") as target:
                target.write(data + "\n")
        else:
            sys.stdout.buffer.write((data + "\n").encode("utf-8"))
    except (ValueError, OSError) as error:
        parser.error(str(error))
    if report["issues"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
