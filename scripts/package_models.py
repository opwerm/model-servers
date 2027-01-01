#!/usr/bin/env python3
"""Pack one model as an OCI artifact and check a published one. See docs/models.md."""

import argparse
import hashlib
import http.client
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import models as listing  # noqa: E402
from models import BLOCK, REPO, Failure, digest  # noqa: E402

REGISTRY = "https://ghcr.io"
PREFIX = "opwerm/models"
HOME = "https://github.com/opwerm/model-servers"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"
ARTIFACT = "application/vnd.opwerm.model.v1"
EMPTY = b"{}"
# What the converter image and its build cache may take.
CONVERTER = 8 * 10**9
SPARE = 10**9


def sha(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def packaged(models, name):
    model = models.get(name)
    if model is None:
        raise Failure(f"unknown model: {name}")
    if "package" not in model:
        raise Failure(f"{name}: the list has no package for it")
    return model


def release_name(model, kind, number):
    p = model["package"]
    return f"v{p['version']}-{p['precision'] if kind == 'model' else 'source'}-r{number}"


def parse_tag(models, tag):
    """The model, the kind and the registry tag of a git tag models/<name>/<release>."""
    found = re.fullmatch(r"models/([^/]+)/(v[^/]+-r([1-9][0-9]*))", tag)
    if not found:
        raise Failure(f"tag {tag} is not models/<name>/v<version>-<precision>-r<n>")
    name, release, number = found.groups()
    model = packaged(models, name)
    kinds = ["model", "source"] if "convert" in model else ["model"]
    for kind in kinds:
        if release == release_name(model, kind, number):
            return model, kind, release
    wanted = " or ".join(f"models/{name}/{release_name(model, k, '<n>')}" for k in kinds)
    raise Failure(f"tag {tag} does not fit the list: {wanted}")


def model_files(model, kind):
    """The model's own files of a package, as the list pins them."""
    if kind == "model" and "convert" in model:
        return [model["convert"]["output"]]
    return model["files"]


def need(model, kind):
    """Bytes of disk that a build takes; the layout holds hard links."""
    total = sum(f["size"] for f in model["files"]) + SPARE
    if "convert" in model and kind == "model":
        total += model["convert"]["output"]["size"] + CONVERTER
    return total


def notice(model, kind, release, commit, source_digest):
    name, source, package = model["name"], model["source"], model["package"]
    upstream = f"https://huggingface.co/{source['repo']}"
    licence = model["licence"]
    converted = kind == "model" and "convert" in model
    lines = [f"# {name} {release}", "", f"For {model['for']}. A model by {package['maker']}.", ""]
    if converted:
        output = model["convert"]["output"]["path"]
        made_from = ", ".join(f["path"] for f in model["files"])
        lines += [
            f"Converted by opwerm from {upstream} at revision {source['revision']}.",
            f"Tool: {package['tool']}.",
            f"Recipe: {HOME}/tree/{commit}/{model['convert']['recipe']}",
            f"Changed file: {output} is not a file of the maker. It was made from {made_from}: {package['change']}.",
            f"The maker's files, unchanged: ghcr.io/{PREFIX}/{name}@{source_digest}",
        ]
    else:
        lines.append(
            "Unchanged copy of the files in SHA256SUMS, except the licence texts and this notice, "
            f"from {upstream} at revision {source['revision']}."
        )
    texts = ", ".join(Path(t).name for t in licence["texts"])
    lines += ["", f"Licence of the model, as its maker states it: {licence['id']} ({texts})."]
    if "stated_at" in licence:
        lines.append(f"Stated at {licence['stated_at']}")
    lines += ["", "No guarantee of any kind: you use these files at your own risk."]
    if model.get("notes"):
        lines += ["", *[f"- {n}" for n in model["notes"]]]
    return "\n".join(lines) + "\n"


def place(source, target):
    if target.exists():
        return
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def build(model, kind, release, args):
    """Write the OCI layout of one package; its manifest digest."""
    converted = kind == "model" and "convert" in model
    if converted and not (re.fullmatch(r"sha256:[0-9a-f]{64}", args.source_digest or "") and args.commit):
        raise Failure("a converted model needs --source-digest and --commit")
    folder = args.dir / model["name"]
    if kind == "source" and "convert" in model:
        folder /= "source"
    blobs = args.out / "blobs" / "sha256"
    if args.out.exists():
        raise Failure(f"{args.out} exists already")
    blobs.mkdir(parents=True)
    layers, titles = [], set()

    def layer(title, size, sum_, path=None, data=None):
        if title in titles:
            raise Failure(f"two files are named {title}")
        titles.add(title)
        if path:
            place(path, blobs / sum_)
        else:
            (blobs / sum_).write_bytes(data)
        layers.append({
            "mediaType": "application/octet-stream",
            "digest": f"sha256:{sum_}",
            "size": size,
            "annotations": {"org.opencontainers.image.title": title},
        })

    def text(title, data):
        layer(title, len(data), sha(data)[7:], data=data)

    for f in model_files(model, kind):
        path = folder / f["path"]
        if not path.is_file():
            raise Failure(f"no file {path}")
        if path.stat().st_size != f["size"] or digest(path) != f["sha256"]:
            raise Failure(f"{path}: not the file of the list")
        layer(f["path"], f["size"], f["sha256"], path=path)
    licence = model["licence"]
    for name in [*licence["texts"], *([licence["notice"]] if "notice" in licence else [])]:
        text(Path(name).name, (args.repo / name).read_bytes())
    text("NOTICE.md", notice(model, kind, release, args.commit, args.source_digest).encode())
    sums = "".join(f"{v['digest'][7:]}  {v['annotations']['org.opencontainers.image.title']}\n" for v in layers)
    text("SHA256SUMS", sums.encode())

    (blobs / sha(EMPTY)[7:]).write_bytes(EMPTY)
    name, source, package = model["name"], model["source"], model["package"]
    what = model["for"] if kind == "model" else f"{model['for']}; the maker's original files"
    annotations = {
        # Where the package is built; GitHub links it to that repository.
        "org.opencontainers.image.source": HOME,
        "org.opencontainers.image.url": f"https://huggingface.co/{source['repo']}/tree/{source['revision']}",
        "org.opwerm.model.revision": source["revision"],
        "org.opencontainers.image.licenses": licence["id"],
        "org.opencontainers.image.version": release,
        "org.opencontainers.image.title": name,
        "org.opencontainers.image.description": f"{name} by {package['maker']}: {what}",
        "org.opwerm.model.origin": "converted" if converted else "copy",
    }
    if converted:
        annotations["org.opwerm.model.source-package"] = args.source_digest
    manifest = encode({
        "schemaVersion": 2,
        "mediaType": MANIFEST,
        "artifactType": ARTIFACT,
        "config": {"mediaType": "application/vnd.oci.empty.v1+json", "digest": sha(EMPTY), "size": len(EMPTY)},
        "layers": layers,
        "annotations": annotations,
    })
    result = sha(manifest)
    (blobs / result[7:]).write_bytes(manifest)
    index = {
        "schemaVersion": 2,
        "manifests": [{
            "mediaType": MANIFEST,
            "digest": result,
            "size": len(manifest),
            "annotations": {"org.opencontainers.image.ref.name": release},
        }],
    }
    (args.out / "index.json").write_bytes(encode(index))
    (args.out / "oci-layout").write_bytes(encode({"imageLayoutVersion": "1.0.0"}))
    if args.notes:
        args.notes.write_text(
            f"Package: `ghcr.io/{PREFIX}/{name}:{release}`\nDigest: `{result}`\n\n"
            f"Files and their SHA-256:\n\n```\n{sums}```\n\n"
            + notice(model, kind, release, args.commit, args.source_digest)
        )
    return result


class Unreachable(Failure):
    def __init__(self, text, code):
        super().__init__(text)
        self.code = code


class Remote:
    """One repository of the registry, read without a login.

    A package that was just pushed may not be there yet, so each request is
    repeated after each of the waits (seconds).
    """

    def __init__(self, registry, name, waits):
        self.base = f"{registry}/v2/{PREFIX}/{name}"
        self.login = f"{registry}/token?scope=repository:{PREFIX}/{name}:pull"
        self.waits = waits
        self.token = None
        try:
            self.renew()
        except Unreachable as e:
            if e.code != 404:  # a registry with no sign-in has no such address
                raise
            self.login = None

    def renew(self):
        self.token = None
        self.token = self.repeat(self.login, lambda r: json.load(r)["token"])

    def get(self, path, read):
        if self.login:  # a token may end while a large file is fetched
            self.renew()
        return self.repeat(f"{self.base}/{path}", read)

    def repeat(self, url, read):
        """What read() makes of the answer; read() raises OSError for a short one."""
        for wait in [*self.waits, None]:
            request = urllib.request.Request(url, headers={"User-Agent": "model-servers", "Accept": MANIFEST})
            if self.token:
                # Not for the storage that a blob redirects to.
                request.add_unredirected_header("Authorization", f"Bearer {self.token}")
            code = None
            try:
                with urllib.request.urlopen(request, timeout=300) as response:
                    return read(response)
            except urllib.error.HTTPError as e:
                code, problem = e.code, f"HTTP {e.code} without a login"
                if code not in (401, 403, 404, 429) and code < 500:
                    raise Unreachable(f"{url}: {problem}", code) from e
            except (OSError, http.client.HTTPException, ValueError, KeyError) as e:
                problem = str(e) or type(e).__name__
            if wait is None:
                raise Unreachable(f"{url}: {problem}", code)
            print(f"  {url}: {problem}; again in {wait:g} s", file=sys.stderr, flush=True)
            time.sleep(wait)


def published(model, kind, release, registry, waits):
    """The digest and the layers of a published package that holds the listed files."""
    remote = Remote(registry, model["name"], waits)

    def read(response):
        raw = response.read()
        return raw, json.loads(raw)

    raw, manifest = remote.get(f"manifests/{release}", read)
    have = {v["annotations"]["org.opencontainers.image.title"]: v for v in manifest["layers"]}
    for f in model_files(model, kind):
        layer = have.get(f["path"], {})
        if (layer.get("digest"), layer.get("size")) != (f"sha256:{f['sha256']}", f["size"]):
            raise Failure(f"{release}: {f['path']} is not the file of the list")
    return remote, sha(raw), manifest["layers"]


def verify(model, kind, release, want, registry, waits):
    """Fetch every file of a published package and compare; nothing is kept."""
    remote, got, layers = published(model, kind, release, registry, waits)
    if got != want:
        raise Failure(f"{release} is {got}, expected {want}")
    for layer in layers:
        title = layer["annotations"]["org.opencontainers.image.title"]

        def read(response):
            h, size = hashlib.sha256(), 0
            while block := response.read(BLOCK):
                h.update(block)
                size += len(block)
            # A cut transfer is tried again; whole and different is not.
            if size < layer["size"]:
                raise OSError(f"cut off after {size} of {layer['size']} bytes")
            if size > layer["size"]:
                raise Failure(f"{title}: {size} bytes, longer than the {layer['size']} of the package")
            if f"sha256:{h.hexdigest()}" != layer["digest"]:
                raise Failure(f"{title}: the right length, but the registry gives other bytes")

        remote.get(f"blobs/{layer['digest']}", read)
        print(f"  {title}: {layer['digest']}", flush=True)


def seconds(text):
    return [float(v) for v in text.split(",") if v]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", help="default: models/models.json of --repo")
    parser.add_argument("--repo", type=Path, default=REPO)
    parser.add_argument("--registry", default=REGISTRY)
    commands = parser.add_subparsers(dest="command", required=True)
    tag = commands.add_parser("tag", help="what a git tag releases, as name=value lines")
    tag.add_argument("tag", nargs="?")
    tag.add_argument("--model", help="instead of a tag: release 1 of this model, for a dry run")
    for command in ("build", "source-digest", "verify"):
        sub = commands.add_parser(command)
        sub.add_argument("tag", help="models/<name>/<release>")
    build_args = commands.choices["build"]
    build_args.add_argument("--dir", type=Path, required=True, help="the --dir of models.py")
    build_args.add_argument("--out", type=Path, required=True, help="the new OCI layout directory")
    build_args.add_argument("--commit", help="the commit of this repository")
    build_args.add_argument("--source-digest", help="of the package with the maker's files")
    build_args.add_argument("--notes", type=Path, help="write release notes here")
    commands.choices["verify"].add_argument("digest")
    for command, waits in (("source-digest", "2,5,10"), ("verify", "5,10,30,60,75")):
        commands.choices[command].add_argument("--waits", type=seconds, default=waits,
                                               help="seconds before each repeat of a request")
    args = parser.parse_args()

    try:
        models = listing.load(args.list or args.repo / "models" / "models.json")
        if args.command == "tag":
            wanted = args.tag
            if args.model:
                model = packaged(models, args.model)
                wanted = f"models/{args.model}/{release_name(model, 'model', 1)}"
            model, kind, release = parse_tag(models, wanted or "")
            converted = kind == "model" and "convert" in model
            source = ""
            if converted:
                source = f"models/{model['name']}/{release_name(model, 'source', model['package']['source_release'])}"
            print(f"tag={wanted}\nname={model['name']}\nkind={kind}\nrelease={release}")
            print(f"converted={str(converted).lower()}\nsource_tag={source}\nneed={need(model, kind)}")
            return 0
        model, kind, release = parse_tag(models, args.tag)
        if args.command == "build":
            print(build(model, kind, release, args))
        elif args.command == "source-digest":
            if kind != "source":
                raise Failure(f"{args.tag} is not a tag of the maker's files")
            print(published(model, kind, release, args.registry, args.waits)[1])
        else:
            verify(model, kind, release, args.digest, args.registry, args.waits)
        return 0
    except (Failure, OSError) as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
