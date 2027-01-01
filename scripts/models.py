#!/usr/bin/env python3
"""Fetch, convert and check the models of models/models.json. See docs/models.md."""

import argparse
import fcntl
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BLOCK = 1 << 20
BOARDS = {"orin", "rk1"}


class Failure(Exception):
    pass


def say(text):
    print(text, flush=True)


def load(path):
    try:
        models = json.loads(Path(path).read_text())["models"]
        return {m["name"]: m for m in models}
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Failure(f"{path}: not a model list: {e!r}") from e


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(BLOCK):
            h.update(block)
    return h.hexdigest()


def matches(path, want):
    return path.is_file() and path.stat().st_size == want["size"] and digest(path) == want["sha256"]


def present(path, want):
    """Whether the file is already there; one that no longer matches is removed."""
    if matches(path, want):
        return True
    if path.exists():
        say(f"  {path.name}: not the pinned file, removed")
        path.unlink()
    return False


def transfer(url, part, size):
    """Append to part from where it ends; a server that ignores the range starts over."""
    have = part.stat().st_size if part.exists() else 0
    if have >= size:
        return
    request = urllib.request.Request(url, headers={"User-Agent": "model-servers"})
    if have:
        request.add_header("Range", f"bytes={have}-")
    with urllib.request.urlopen(request, timeout=60) as response:
        resumed = have and response.status == 206
        if resumed and not response.headers.get("Content-Range", "").startswith(f"bytes {have}-"):
            part.unlink()
            raise Failure(f"{url}: the server resumed at another place")
        got = have if resumed else 0
        with open(part, "ab" if resumed else "wb") as out:
            while block := response.read(BLOCK):
                got += len(block)
                if got > size:
                    break
                out.write(block)
        if got > size:
            part.unlink()
            raise Failure(f"{url}: longer than the pinned {size} bytes")


def fetch(url, target, want, partial, retries):
    if present(target, want):
        return
    partial.mkdir(parents=True, exist_ok=True)
    # The sum is in the name, so a part of another revision is never resumed.
    part = partial / f"{target.name}.{want['sha256'][:12]}.part"
    say(f"  {target.name}: fetching {want['size']} bytes")
    for attempt in range(retries + 1):
        problem = "the transfer stopped early"
        try:
            transfer(url, part, want["size"])
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429:
                raise Failure(f"{url}: HTTP {e.code}") from e
            problem = f"HTTP {e.code}"
        except (OSError, http.client.HTTPException) as e:
            problem = str(e)
        if part.exists() and part.stat().st_size == want["size"]:
            break
        if attempt == retries:
            raise Failure(f"{url}: {problem}; run again to resume")
        time.sleep(min(2**attempt, 30))
    got = digest(part)
    if got != want["sha256"]:
        part.unlink()
        raise Failure(f"{url}: SHA-256 is {got}, pinned is {want['sha256']}")
    target.parent.mkdir(parents=True, exist_ok=True)
    part.replace(target)


def tail(text):
    return "\n".join(text.splitlines()[-30:])


def run(command):
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if result.returncode:
        raise Failure(f"{' '.join(command[:3])} failed:\n{tail(result.stdout)}")


def convert(model, folder, repo):
    recipe = repo / model["convert"]["recipe"]
    output = model["convert"]["output"]
    source = folder / "source"
    # The converter reads the whole directory, so nothing may be added to it.
    listed = {f["path"] for f in model["files"]}
    extra = sorted(str(p.relative_to(source)) for p in source.rglob("*") if str(p.relative_to(source)) not in listed)
    if extra:
        raise Failure(f"{source} holds files that are not in the list: {', '.join(extra)}")

    tag = f"model-servers/convert-{model['name']}:local"
    say("  building the converter")
    run(["docker", "buildx", "build", "--load", "--platform", "linux/amd64", "-t", tag, str(recipe)])

    work = folder / "convert.tmp"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    name = model["convert"]["source_dir"]
    say(f"  converting to {output['path']}")
    run([
        "docker", "run", "--rm", "--platform", "linux/amd64", "--network", "none",
        "--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp",
        "-v", f"{source}:/work/{name}:ro", "-v", f"{work}:/out",
        tag, f"/work/{name}", *model["convert"]["args"], "--outfile", f"/out/{output['path']}",
    ])
    made = work / output["path"]
    if not made.is_file():
        raise Failure(f"the converter wrote no {output['path']}")
    size, got = made.stat().st_size, digest(made)
    if (size, got) != (output["size"], output["sha256"]):
        rejected = folder / f"{output['path']}.rejected"
        made.replace(rejected)
        work.rmdir()
        raise Failure(
            f"the result differs from the list: {size} bytes, SHA-256 {got}; "
            f"listed {output['size']} bytes, {output['sha256']}. It is at {rejected}"
        )
    made.replace(folder / output["path"])
    work.rmdir()


def prepare(model, args, source_only=False):
    folder = args.dir / model["name"]
    folder.mkdir(parents=True, exist_ok=True)
    say(model["name"])
    with open(folder / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        conversion = model.get("convert")
        results = [conversion["output"]] if conversion else model["files"]
        done = conversion and not source_only and present(folder / conversion["output"]["path"], conversion["output"])
        if not done:
            into = folder / "source" if conversion else folder
            source = model["source"]
            for f in model["files"]:
                url = f"{args.url}/{source['repo']}/resolve/{source['revision']}/{f['path']}"
                fetch(url, into / f["path"], f, folder / "partial", args.retries)
            partial = folder / "partial"
            if partial.is_dir() and not any(partial.iterdir()):
                partial.rmdir()
            if conversion and not source_only:
                convert(model, folder, args.repo)
        for text in model["licence"]["texts"]:
            shutil.copyfile(args.repo / text, folder / Path(text).name)
        if not (conversion and source_only):
            sums = "".join(f"{f['sha256']}  {f['path']}\n" for f in results)
            (folder / "SHA256SUMS").write_text(sums)
    say(f"  ready in {folder}")


def arg_defaults(dockerfile):
    """The first default of each ARG."""
    values = {}
    for name, value in re.findall(r"(?m)^ARG ([A-Za-z0-9_]+)=(\S+)", dockerfile):
        values.setdefault(name, value)
    return values


def inside(path):
    path = Path(path)
    return bool(path.parts) and not path.is_absolute() and ".." not in path.parts


def shape(model):
    problems = []
    name = model.get("name", "?")

    def need(ok, what):
        if not ok:
            problems.append(f"{name}: {what}")

    for key in ("name", "for", "boards", "servers", "form", "licence", "source", "files"):
        need(model.get(key), f"no {key}")
    if problems:
        return problems
    need(re.fullmatch(r"[a-z0-9][a-z0-9.-]*", name), "name: small letters, digits, dots and dashes")
    need(set(model["boards"]) <= BOARDS, f"boards are {sorted(BOARDS)}")
    need(re.fullmatch(r"[0-9a-f]{40}", model["source"]["revision"]), "the revision is not a full commit")
    licence = model["licence"]
    paths = [*licence.get("texts", []), *([licence["notice"]] if "notice" in licence else [])]
    files = list(model["files"])
    if "convert" in model:
        files.append(model["convert"]["output"])
        paths += [model["convert"]["recipe"], model["convert"]["source_dir"]]
        # The converter trusts code of a model repository, and a pickle is code.
        for f in model["files"]:
            file = Path(f["path"]).name.lower()
            code = file.endswith((".py", ".pt", ".pth", ".pkl", ".pickle", ".ckpt")) or (file.endswith(".bin") and "pytorch_model" in file)
            need(not code, f"{f['path']}: a converted model takes no code and no pickle")
    for path in paths:
        need(inside(path), f"{path}: not a path inside its folder")
    for f in files:
        path = Path(f["path"])
        need(inside(path), f"{path}: not a path inside the folder")
        need(re.fullmatch(r"[0-9a-f]{64}", f["sha256"]), f"{path}: not a SHA-256")
        need(isinstance(f["size"], int) and f["size"] > 0, f"{path}: no size")
    if "package" in model:
        problems += [f"{name}: package: {p}" for p in package_shape(model)]
    return problems


def package_shape(model):
    """What a release needs: the words of its git tag and registry tag, and of its NOTICE."""
    package = model["package"]
    problems = []
    # Both go into a git tag and an OCI tag, and the name into a repository.
    if not re.fullmatch(r"[a-z0-9]+((\.|-+)[a-z0-9]+)*", model["name"]):
        problems.append("the name is not a repository name")
    if not re.fullmatch(r"[0-9a-z]+(\.[0-9a-z]+)*", str(package.get("version", ""))):
        problems.append("version: small letters and digits, with dots between")
    precision = str(package.get("precision", ""))
    if precision == "source" or not re.fullmatch(r"[a-z0-9]+(_[a-z0-9]+)*", precision):
        problems.append("precision: small letters and digits, with _ between, not source")
    if not package.get("maker"):
        problems.append("no maker")
    if "convert" in model:
        problems += [f"no {key}" for key in ("tool", "change") if not package.get(key)]
        number = package.get("source_release")
        if not (isinstance(number, int) and number > 0):
            problems.append("source_release: the release of the maker's files")
    notice = model["licence"].get("notice")
    if notice and Path(notice).name in ("NOTICE.md", "SHA256SUMS"):
        problems.append("licence notice: this name is taken")
    return problems


def check(models, repo):
    """Every way the list is malformed or differs from a server's Dockerfile."""
    problems = [p for m in models.values() for p in shape(m)]
    if problems:
        return problems
    for m in models.values():
        needed = [*m["licence"]["texts"]]
        if "notice" in m["licence"]:
            needed.append(m["licence"]["notice"])
        if "convert" in m:
            needed.append(f"{m['convert']['recipe']}/Dockerfile")
        problems += [f"{m['name']}: no file {p}" for p in needed if not (repo / p).is_file()]
        recipe = repo / m.get("convert", {}).get("recipe", "") / "Dockerfile"
        if "convert" in m and "package" in m and recipe.is_file():
            for commit in re.findall(r"\b[0-9a-f]{40}\b", m["package"]["tool"]):
                if commit not in recipe.read_text():
                    problems.append(f"{m['name']}: the recipe does not have the commit {commit} of package.tool")

    dockerfiles = {p.relative_to(repo).as_posix(): p.read_text() for p in sorted(repo.glob("*/Dockerfile*"))}
    pinned = set()
    for m in models.values():
        source = m["source"]
        for pin in m.get("pins", []):
            where = pin["dockerfile"]
            text = dockerfiles.get(where)
            if text is None:
                problems.append(f"{m['name']}: no {where}")
                continue
            values = arg_defaults(text)
            file = m["files"][0]
            path = file["path"]
            wanted = {pin["revision_arg"]: source["revision"], pin["sha256_arg"]: file["sha256"]}
            if "file_arg" in pin:
                wanted[pin["file_arg"]] = path
                path = "${%s}" % pin["file_arg"]
            for arg, value in wanted.items():
                if values.get(arg) != value:
                    problems.append(f"{m['name']}: {where} has {arg}={values.get(arg)}, the list has {value}")
            url = f"huggingface.co/{source['repo']}/resolve/${{{pin['revision_arg']}}}/{path}"
            if url not in text:
                problems.append(f"{m['name']}: {where} does not download {url}")
            pinned.add((where, url))
    for where, text in dockerfiles.items():
        for url in re.findall(r"huggingface\.co/[^\s\"']+/resolve/[^\s\"']+", text):
            if (where, url) not in pinned:
                problems.append(f"{where} downloads {url}, which no model of the list pins")
    return problems


def main():
    cache = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    default = os.environ.get("MODELS_DIR") or Path(cache) / "model-servers" / "models"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", help="default: models/models.json of --repo")
    parser.add_argument("--repo", type=Path, default=REPO, help="where licence texts, recipes and Dockerfiles are")
    parser.add_argument("--dir", type=Path, default=Path(default), help="where the models go (MODELS_DIR)")
    parser.add_argument("--url", default="https://huggingface.co")
    parser.add_argument("--retries", type=int, default=5)
    commands = parser.add_subparsers(dest="command", required=True)
    get = commands.add_parser("get", help="fetch, convert and check")
    get.add_argument("names", nargs="*")
    get.add_argument("--all", action="store_true")
    get.add_argument("--source-only", action="store_true", help="the maker's files alone, no conversion")
    commands.add_parser("check", help="compare the list with the Dockerfiles")
    args = parser.parse_args()

    try:
        models = load(args.list or args.repo / "models" / "models.json")
        if args.command == "check":
            problems = check(models, args.repo)
            for p in problems:
                say(p)
            say(f"{len(models)} models, {len(problems)} problems")
            return 1 if problems else 0

        names = list(models) if args.all else args.names
        unknown = [n for n in names if n not in models]
        if unknown or not names:
            what = f"unknown model: {', '.join(unknown)}" if unknown else "which model?"
            raise Failure(f"{what}\nthe models: {', '.join(models)}")
        args.dir = args.dir.expanduser().resolve()
        if args.dir.is_relative_to(args.repo.resolve()):
            raise Failure(f"{args.dir} is inside the repository")
        failed = []
        for n in names:
            try:
                prepare(models[n], args, args.source_only)
            except (Failure, OSError) as e:
                say(f"  {e}")
                failed.append(n)
        if failed:
            raise Failure(f"failed: {', '.join(failed)}")
        return 0
    except Failure as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
