#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["pyyaml"]
# ///
"""Compile index.json's derived fields from the bindings in this repository.

An index entry for a binding kept here has two kinds of field:

  derived   vendor, role, entity_type, needs, provides, credentials, sha256:
            read from <path>/binding.yaml and its directory hash. Never
            edit these by hand; this script writes them.
  curated   description, tier, since, source (the pin): written by hand.
            `--pin <id>` moves a pin to HEAD.

Usage:
  scripts/index.py                 rewrite index.json's derived fields
  scripts/index.py --pin <id>...   also pin each entry to HEAD (adds a row
                                   for a binding the index does not list yet)
  scripts/index.py --check         change nothing; exit 1 on drift, on a
                                   pin whose content does not match sha256,
                                   or on a binding the index does not list

Entries that point at another repository (community) and process entries
(kind: process) are left as they are.
"""

import argparse
import datetime
import hashlib
import json
import os
import subprocess
import sys

try:
    import yaml
except ImportError:
    sys.exit("scripts/index.py needs PyYAML: run `python3 -m pip install pyyaml`, "
             "or run the script with `uv run scripts/index.py`")

REPO_URL = "github.com/gtme-run/gtme-bindings"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "index.json")
HASH = os.path.join(ROOT, "scripts", "hash.sh")
PLACEHOLDER = "(write one sentence: what this binding does and what it costs)"

# Key order of a binding entry, as the index has always written it.
ORDER = ["id", "description", "vendor", "role", "entity_type", "needs",
         "provides", "credentials", "source", "sha256", "tier", "since"]


def git(*args):
    return subprocess.check_output(["git", "-C", ROOT, *args], text=True).strip()


def dir_hash(path):
    return subprocess.check_output([HASH, path], text=True).strip()


def hash_at(sha, path):
    """Content hash of <path> as committed at <sha>, or None if absent:
    scripts/hash.sh's rule (sha256 over files sorted by slash path, each
    written as path NUL body NUL, .source.json excluded), read from git."""
    try:
        listing = subprocess.check_output(
            ["git", "-C", ROOT, "ls-tree", "-r", "-z", "--full-tree", sha, "--", path],
            stderr=subprocess.DEVNULL)
    except subprocess.CalledProcessError:
        return None
    files = []
    for item in listing.split(b"\0"):
        if not item:
            continue
        meta, name = item.split(b"\t", 1)
        rel = name[len(path.encode()) + 1:]
        if meta.split()[1] == b"blob" and rel.split(b"/")[-1] != b".source.json":
            files.append((rel, meta.split()[2]))
    if not files:
        return None
    h = hashlib.sha256()
    for rel, obj in sorted(files):
        h.update(rel + b"\0")
        h.update(subprocess.check_output(["git", "-C", ROOT, "cat-file", "blob", obj.decode()]))
        h.update(b"\0")
    return h.hexdigest()


def binding_dirs():
    return sorted(d for d in os.listdir(ROOT)
                  if os.path.isfile(os.path.join(ROOT, d, "binding.yaml")))


def derived(path):
    """The index fields a binding directory determines."""
    with open(os.path.join(ROOT, path, "binding.yaml")) as f:
        b = yaml.safe_load(f)
    out = {
        "id": b["id"],
        "vendor": b["id"].split("/", 1)[0],
        "role": b["role"],
        "entity_type": b["entity_type"],
    }
    needs = b.get("needs")
    if isinstance(needs, dict) and needs.get("properties"):
        out["needs"] = list(needs["properties"])
    provides = (b.get("provides") or {}).get("properties")
    if provides:
        out["provides"] = list(provides)
    if b.get("credentials"):
        out["credentials"] = list(b["credentials"])
    out["sha256"] = dir_hash(os.path.join(ROOT, path))
    return out


def ordered(entry):
    keys = [k for k in ORDER if k in entry] + [k for k in entry if k not in ORDER]
    return {k: entry[k] for k in keys}


def ours(entry):
    return (entry["source"]["url"] == REPO_URL
            and entry.get("kind", "binding") == "binding")


def build(ix, pins):
    """Return (new index, problems). pins: ids to pin to HEAD."""
    problems = []
    by_path = {e["source"]["path"]: e for e in ix["bindings"] if ours(e)}
    head = git("rev-parse", "HEAD") if pins else None
    pinned = set()
    out = []
    for e in ix["bindings"]:
        if not ours(e):
            out.append(e)
            continue
        path = e["source"]["path"]
        if not os.path.isfile(os.path.join(ROOT, path, "binding.yaml")):
            problems.append(f"{e['id']}: no binding.yaml at {path}/")
            out.append(e)
            continue
        d = derived(path)
        if d["id"] != e["id"]:
            problems.append(f"{e['id']}: {path}/binding.yaml says id {d['id']}")
        new = {k: v for k, v in e.items()
               if k not in ("vendor", "role", "entity_type", "needs",
                            "provides", "credentials", "sha256")}
        new.update(d)
        if e["id"] in pins:
            new["source"] = dict(e["source"], sha=head)
            pinned.add(e["id"])
        out.append(ordered(new))

    # A binding directory the index does not list.
    for path in binding_dirs():
        if path in by_path:
            continue
        d = derived(path)
        if d["id"] not in pins:
            problems.append(f"{d['id']}: {path}/ is not in index.json "
                            f"(run scripts/index.py --pin {d['id']})")
            continue
        today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        row = dict(d, description=PLACEHOLDER,
                   source={"url": REPO_URL, "path": path, "ref": "main", "sha": head},
                   tier="verified", since=today)
        out.append(ordered(row))
        pinned.add(d["id"])

    for missing in sorted(set(pins) - pinned):
        problems.append(f"{missing}: no such binding to pin")
    for e in out:
        if e.get("description") == PLACEHOLDER:
            problems.append(f"{e['id']}: write its description in index.json")

    new_ix = dict(ix, bindings=out)
    return new_ix, problems


def in_history(sha):
    """Whether <sha> is HEAD or an ancestor of it. A pin outside the
    branch's history is a commit an amend, rebase or squash left behind:
    it can still be in the local object store, but not on the registry."""
    return subprocess.run(["git", "-C", ROOT, "merge-base", "--is-ancestor", sha, "HEAD"],
                          stderr=subprocess.DEVNULL).returncode == 0


def check_pins(ix):
    """Each pinned commit must hold the content the entry's sha256 names:
    that is what `gtme adapters add` fetches and compares."""
    problems = []
    for e in ix["bindings"]:
        if not ours(e):
            continue
        src = e["source"]
        got = hash_at(src["sha"], src["path"])
        if got is None:
            problems.append(f"{e['id']}: pin {src['sha'][:7]} is not in this "
                            f"clone or has no {src['path']}/ "
                            f"(scripts/index.py --pin {e['id']})")
        elif not in_history(src["sha"]):
            problems.append(f"{e['id']}: pin {src['sha'][:7]} is not in this branch's "
                            f"history, so an amend or rebase replaced it "
                            f"(scripts/index.py --pin {e['id']})")
        elif got != e.get("sha256"):
            problems.append(f"{e['id']}: content at pin {src['sha'][:7]} hashes "
                            f"{got[:12]}, index says {e.get('sha256', '')[:12]} "
                            f"(commit the binding, then scripts/index.py --pin {e['id']})")
    return problems


def dump(ix):
    return json.dumps(ix, indent=2, ensure_ascii=False) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true",
                    help="change nothing; exit 1 on drift or a bad pin")
    ap.add_argument("--pin", nargs="+", default=[], metavar="ID",
                    help="pin these entries to HEAD")
    args = ap.parse_args()
    if args.check and args.pin:
        ap.error("--check and --pin do not combine")

    with open(INDEX) as f:
        text = f.read()
    ix = json.loads(text)
    new_ix, problems = build(ix, set(args.pin))

    if args.check:
        if dump(new_ix) != text:
            for o, n in zip(ix["bindings"], new_ix["bindings"]):
                if o == n:
                    continue
                if o.get("sha256") != n.get("sha256"):
                    problems.append(f"{n['id']}: its folder changed since it was pinned "
                                    f"(commit the change, then scripts/index.py --pin {n['id']})")
                else:
                    problems.append(f"{n['id']}: index row does not match its binding "
                                    f"(run scripts/index.py)")
        problems += check_pins(ix)
        for p in problems:
            print(p)
        if problems:
            return 1
        print(f"{len(ix['bindings'])} entries, derived fields and pins consistent")
        return 0

    if dump(new_ix) != text:
        new_ix["generated_at"] = datetime.datetime.now(
            datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        new_ix = {"version": new_ix["version"],
                  "generated_at": new_ix["generated_at"],
                  "bindings": new_ix["bindings"]}
        with open(INDEX, "w") as f:
            f.write(dump(new_ix))
        print("index.json updated")
    else:
        print("index.json already current")
    # A rewritten sha256 that the pinned commit doesn't hold: say so now,
    # not in CI.
    problems += [p for p in check_pins(new_ix) if p not in problems]
    for p in problems:
        print(p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
