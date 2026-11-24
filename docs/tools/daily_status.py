#!/usr/bin/env python3
"""LexFlow daily status - the ONE deterministic script (no model) behind the daily tracker update.

Who runs it: operator-installer (09:00, primary), Admy (09:30, fallback 1), Smoothy (10:00, fallback 2).
Any agent may run it by hand. It is safe to run twice: a stamp file makes every run after the first
successful one of the day a no-op (exit 0, prints SKIP).

What it does (no LLM):
  1. stamp check   -> ~/.hermes/state/lexflow-daily-status.stamp.json  (skip if today is already done)
  2. evidence      -> git HEAD/log/ahead-behind, working-tree changes, prod probes (/health, /login),
                      Kanban counts, roadmap column counts; written to
                      ~/.hermes/state/lexflow-daily-evidence-YYYY-MM-DD.json
  3. tracker       -> sets `last_updated` in docs/LexFlow_Agentic_Roadmap.json (in place, nothing else)
  4. validate      -> docs/tools/validate_roadmap.py (exit code recorded, never hidden)
  5. commit        -> local commit of the roadmap only (NEVER pushes: a push to lexflow_hermes_v1 deploys)
  6. stamp         -> written last; printed summary is what the model turns into one paragraph.

Authority: docs/LexFlow_Agentic_Roadmap.json (this repo). Paths via env, no literals beyond defaults.
Usage: daily_status.py [--by NAME] [--repo PATH] [--force] [--no-commit]
"""
import argparse, datetime, json, os, pathlib, re, sqlite3, subprocess, sys, urllib.error, urllib.request

HOME = pathlib.Path.home()
STATE = pathlib.Path(os.environ.get("LEXFLOW_STATE_DIR", HOME / ".hermes" / "state"))
PROD = os.environ.get("LEXFLOW_PROD_URL", "https://web-production-031a6.up.railway.app")
KANBAN = HOME / ".hermes" / "kanban.db"


def sh(repo, *args):
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=20).stdout.strip()
    except Exception as e:  # never crash the status run on a git hiccup
        return f"<git error: {e}>"


def probe(path):
    try:
        with urllib.request.urlopen(PROD + path, timeout=15) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def kanban_counts():
    try:
        con = sqlite3.connect(str(KANBAN), timeout=5)
        rows = con.execute("select status, count(*) from tasks group by status").fetchall()
        con.close()
        return {k: v for k, v in rows}
    except Exception as e:
        return {"error": str(e)[:80]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--by", default=os.environ.get("USER", "unknown"))
    ap.add_argument("--repo", default=str(pathlib.Path(__file__).resolve().parents[2]))
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-commit", action="store_true")
    a = ap.parse_args()

    repo = pathlib.Path(a.repo)
    roadmap = repo / "docs" / "LexFlow_Agentic_Roadmap.json"
    today = datetime.date.today().isoformat()
    stamp = STATE / "lexflow-daily-status.stamp.json"
    STATE.mkdir(parents=True, exist_ok=True)

    if stamp.exists() and not a.force:
        try:
            s = json.loads(stamp.read_text())
            if s.get("date") == today and s.get("done"):
                print(f"SKIP already done today by {s.get('by')} at {s.get('at')} (validate rc={s.get('validate_rc')})")
                return 0
        except Exception:
            pass

    data = json.loads(roadmap.read_text())
    tasks = data.get("tasks") or data.get("nodes") or []
    columns = {}
    for t in tasks:
        columns[t.get("column", "?")] = columns.get(t.get("column", "?"), 0) + 1

    branch = sh(repo, "rev-parse", "--abbrev-ref", "HEAD")
    ahead = sh(repo, "rev-list", "--count", "origin/lexflow_hermes_v1..HEAD")
    evidence = {
        "date": today, "by": a.by, "repo": str(repo), "branch": branch,
        "head": sh(repo, "log", "-1", "--format=%h %cs %s")[:160],
        "git_log_15": sh(repo, "log", "-15", "--format=%h %cs %s").splitlines(),
        "ahead_of_origin_lexflow_hermes_v1": ahead,
        "dirty_files": len([l for l in sh(repo, "status", "--porcelain").splitlines() if not l.startswith("??")]),
        "prod": {"url": PROD, "/health": probe("/health"), "/login": probe("/login")},
        "kanban": kanban_counts(),
        "roadmap_columns": columns, "roadmap_nodes": len(tasks),
        "previous_last_updated": data.get("last_updated"),
    }

    # 3. tracker: touch ONLY last_updated, textually, so the diff stays one line
    text = roadmap.read_text()
    import re
    new_text, n = re.subn(r'("last_updated"\s*:\s*")[^"]*(")', rf"\g<1>{today}\g<2>", text, count=1)
    if n:
        roadmap.write_text(new_text)

    # 4. validate (rc recorded, never hidden)
    v = subprocess.run([sys.executable, str(repo / "docs" / "tools" / "validate_roadmap.py")], capture_output=True, text=True, timeout=60)
    evidence["validate_rc"] = v.returncode
    evidence["validate_output"] = (v.stdout + v.stderr).strip()[-1500:]

    # 5. local commit of the roadmap only
    evidence["committed"] = False
    if not a.no_commit and sh(repo, "status", "--porcelain", "--", "docs/LexFlow_Agentic_Roadmap.json"):
        sh(repo, "add", "docs/LexFlow_Agentic_Roadmap.json")
        sh(repo, "commit", "-m", f"docs(roadmap): daily status {today} (script, by {a.by})", "--", "docs/LexFlow_Agentic_Roadmap.json")
        evidence["committed"] = True

    (STATE / f"lexflow-daily-evidence-{today}.json").write_text(json.dumps(evidence, indent=2))
    stamp.write_text(json.dumps({"date": today, "done": True, "by": a.by, "validate_rc": v.returncode,
                                 "at": datetime.datetime.now().isoformat(timespec="seconds")}))
    print(json.dumps({k: evidence[k] for k in ("date", "by", "branch", "head", "ahead_of_origin_lexflow_hermes_v1",
                                               "prod", "kanban", "roadmap_columns", "validate_rc", "committed")}, indent=2))
    if v.returncode:
        print("VALIDATE VIOLATIONS:\n" + evidence["validate_output"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
