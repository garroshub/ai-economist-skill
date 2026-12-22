"""Refresh the canonical snapshot without committing a developer's working tree."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = "dashboard/public/snapshot.json"
LIVE = "https://garroshub.github.io/ai-economist-skill/snapshot.json"
REMOTE = "https://github.com/garroshub/ai-economist-skill.git"


def git(directory, *args):
    return subprocess.check_output(["git","-C",str(directory),*args],text=True).strip()


def is_canonical(url):
    return url.rstrip("/").removesuffix(".git").lower() in (
        "https://github.com/garroshub/ai-economist-skill",
        "git@github.com:garroshub/ai-economist-skill",
        "ssh://git@github.com/garroshub/ai-economist-skill")


def wait_for_pages(expected, seconds=300):
    limit = time.monotonic() + seconds
    while True:
        try:
            link = f"{LIVE}?v={int(time.time())}"
            with urllib.request.urlopen(link,timeout=12) as r:
                if json.load(r) == expected:
                    print("Verified live:", LIVE)
                    return True
        except (OSError,ValueError):
            pass
        if time.monotonic() >= limit:
            print("Push accepted; Pages has not yet served the expected snapshot.",file=sys.stderr)
            return False
        time.sleep(10)


def commit_identity(directory):
    def configured(key):
        return subprocess.run(["git","-C",str(directory),"config","--get",key],
                              capture_output=True,text=True).stdout.strip()
    name = os.environ.get("GIT_AUTHOR_NAME") or configured("user.name")
    email = os.environ.get("GIT_AUTHOR_EMAIL") or configured("user.email")
    if name and email:
        return []
    gh = shutil.which("gh")
    if not gh:
        raise ValueError("Configure a Git author or sign in to the GitHub CLI before publishing")
    result = subprocess.run([gh,"api","--hostname","github.com","user","--jq",'[.login, (.id|tostring)]|@tsv'],
                            capture_output=True,text=True,timeout=20)
    who = result.stdout.strip().split()
    if result.returncode or len(who)!=2 or not re.fullmatch(r"[A-Za-z0-9-]+",who[0]) or not who[1].isdigit():
        raise ValueError("A Git author or authenticated GitHub CLI identity is required")
    login,uid=who
    return ["-c","user.name="+login,"-c","user.email="+uid+"+"+login+"@users.noreply.github.com"]


def publish():
    # Use the source checkout only to store git worktree metadata and the local env path.
    # No caller file, index entry, branch head, or unstaged edit is staged or replaced.
    if not is_canonical(git(ROOT,"remote","get-url","origin")) or not is_canonical(git(ROOT,"remote","get-url","--push","origin")):
        raise ValueError("Refusing to publish: origin is not garroshub/ai-economist-skill")
    git(ROOT,"fetch","--no-tags","origin","refs/heads/main")
    base = git(ROOT,"rev-parse","FETCH_HEAD")
    with tempfile.TemporaryDirectory(prefix="ai-economist-pages-") as parent:
        tree=Path(parent)/"release"
        git(ROOT,"worktree","add","--detach",str(tree),base)
        try:
            env=os.environ.copy()
            # Only the refresh process opens the specific local .env, and only for FRED_API_KEY.
            env.setdefault("AI_ECONOMIST_FRED_ENV",str(ROOT/"economics-ml"/".env"))
            runner = tree/"scripts"/"refresh_snapshot.py"
            if not runner.is_file():
                raise ValueError("Deploy the refresh tooling to main before using --publish")
            subprocess.run([sys.executable,str(runner)],cwd=tree,env=env,check=True)
            expected=json.loads((tree/TARGET).read_text(encoding="utf-8"))
            changed=git(tree,"diff","--name-only","HEAD","--").splitlines()
            if any(path != TARGET for path in changed):
                raise ValueError("Unexpected tracked changes in release worktree")
            if changed:
                git(tree,"add","--",TARGET)
                git(tree,*commit_identity(tree),"commit","-m",f"Refresh macro snapshot for {expected['asOf']}")
                git(tree,"push","origin","HEAD:refs/heads/main")
                print("Published commit:",git(tree,"rev-parse","HEAD"))
            else:
                print("Unchanged snapshot; no commit.")
            return wait_for_pages(expected)
        finally:
            git(ROOT,"worktree","remove","--force",str(tree))


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--publish",action="store_true",help="Fetch latest main, run in an isolated worktree, push only the validated JSON and verify Pages")
    args=ap.parse_args()
    if args.publish:
        if not publish():
            raise SystemExit(2)
    else:
        subprocess.run([sys.executable,str(ROOT/"scripts"/"refresh_snapshot.py")],cwd=ROOT,check=True)

if __name__=="__main__":
    main()
