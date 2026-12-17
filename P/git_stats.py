#!/usr/bin/env python3
"""Statistiques Git rapides par auteur (fusion par nom sans email) et résumé global du dépôt."""

from __future__ import annotations

import argparse
import csv
import heapq
import io
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime


BASE_BRANCH_NAMES = {"main", "master", "dev", "develop", "trunk"}

PR_MERGE_RE = re.compile(r"^Merge pull request #\d+ from [^/\s]+/(.+)$")
GITLAB_MR_RE = re.compile(r"^Merge branch '([^']+)' into '([^']+)'$")
GIT_MERGE_RE = re.compile(
    r"^Merge (?:remote-tracking )?branch '(?:[^'/]+/)?([^']+)'(?: into ([^\s]+))?"
)
BITBUCKET_MERGE_RE = re.compile(r"^Merged in ([^\s]+)")


def fmt_int(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def fmt_duration(seconds: float) -> str:
    if seconds < 0:
        return "-"
    s = int(round(seconds))
    if s < 60:
        return f"{s}s"
    m, s = divmod(s, 60)
    if m < 60:
        return f"{m}m {s:02d}s" if s else f"{m}m"
    h, m = divmod(m, 60)
    if h < 24:
        return f"{h}h {m:02d}m" if m else f"{h}h"
    d, h = divmod(h, 24)
    if d < 365:
        return f"{d}j {h}h" if h else f"{d}j"
    y, d = divmod(d, 365)
    return f"{y}a {d}j" if d else f"{y}a"


def fmt_ts(ts: int, mode: str = "full") -> str:
    dt = datetime.fromtimestamp(ts)
    if mode == "mini":
        return dt.strftime("%d/%m/%y")
    if mode == "short":
        return dt.strftime("%Y-%m-%d")
    return dt.strftime("%Y-%m-%d %H:%M")


def run_git(repo: str, args: list[str]) -> str:
    cmd = ["git", "-C", repo, "-c", "core.quotepath=false", *args]
    res = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or f"git exited with code {res.returncode}")
    return res.stdout


def extract_branch_from_merge_subject(subject: str) -> tuple[str | None, str | None]:
    """Retourne (branche_source, branche_cible) si le message correspond à un merge de branche."""
    s = subject.strip()
    m = PR_MERGE_RE.match(s)
    if m:
        return m.group(1).strip(), None
    m = GITLAB_MR_RE.match(s)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    m = GIT_MERGE_RE.match(s)
    if m:
        src = m.group(1).strip()
        tgt = m.group(2).strip() if m.group(2) else None
        return src, tgt
    m = BITBUCKET_MERGE_RE.match(s)
    if m:
        return m.group(1).strip(), None
    return None, None


def exclusive_commits(
    base_hashes: list[str],
    tip_hashes: list[str],
    idx_map: dict[str, int],
    parents_map: dict[str, list[str]],
) -> list[str]:
    """Retourne les commits atteignables depuis tip_hashes mais pas depuis base_hashes.

    Exploite l'ordre topologique (idx[enfant] < idx[parent]) en O(taille_branche log taille_branche).
    """
    color: dict[str, int] = {}
    heap: list[tuple[int, str]] = []
    in_heap: set[str] = set()
    active_2: set[str] = set()

    for h in base_hashes:
        if h in idx_map:
            color[h] = color.get(h, 0) | 1
            if h not in in_heap:
                heapq.heappush(heap, (idx_map[h], h))
                in_heap.add(h)

    for h in tip_hashes:
        if h in idx_map:
            prev = color.get(h, 0)
            color[h] = prev | 2
            if (color[h] & 1) == 0:
                active_2.add(h)
            else:
                active_2.discard(h)
            if h not in in_heap:
                heapq.heappush(heap, (idx_map[h], h))
                in_heap.add(h)

    result: list[str] = []
    while active_2 and heap:
        _, u = heapq.heappop(heap)
        in_heap.discard(u)
        c = color[u]
        if c == 2:
            active_2.discard(u)
            result.append(u)
        elif c == 3:
            active_2.discard(u)

        for p in parents_map.get(u, ()):
            if p not in idx_map:
                continue
            prev_p = color.get(p, 0)
            new_p = prev_p | c
            if new_p != prev_p:
                color[p] = new_p
                if new_p == 2:
                    active_2.add(p)
                else:
                    active_2.discard(p)
            if p not in in_heap:
                heapq.heappush(heap, (idx_map[p], p))
                in_heap.add(p)

    return result


def collect_stats(
    repo: str,
    ref: str | None = None,
    since: str | None = None,
    until: str | None = None,
    case_sensitive: bool = False,
    aliases: dict[str, str] | None = None,
    exclude_merges: bool = False,
) -> dict:
    # Vérifier que c'est un dépôt Git valide
    try:
        top = run_git(repo, ["rev-parse", "--show-toplevel"]).strip()
    except RuntimeError as e:
        raise SystemExit(f"Erreur : '{repo}' n'est pas un dépôt Git valide ({e}).")

    aliases_norm = {}
    if aliases:
        for k, v in aliases.items():
            key = k.strip() if case_sensitive else k.strip().lower()
            aliases_norm[key] = v.strip()

    def normalize_key(name: str) -> str:
        clean = " ".join(name.strip().split())
        lookup = clean if case_sensitive else clean.lower()
        if lookup in aliases_norm:
            target = aliases_norm[lookup]
            return target if case_sensitive else target.lower()
        return lookup

    def resolve_display(raw_name: str) -> str:
        clean = " ".join(raw_name.strip().split())
        lookup = clean if case_sensitive else clean.lower()
        return aliases_norm.get(lookup, clean)

    # 1. Récupération en un seul appel de tout l'historique topologique + numstat
    log_args = [
        "log",
        "--topo-order",
        "--no-renames",
        "--numstat",
        "--format=__COMMIT__%n%H%x00%P%x00%an%x00%ae%x00%at%x00%s",
    ]
    if ref:
        log_args.append(ref)
    else:
        log_args.append("--all")
    if since:
        log_args.append(f"--since={since}")
    if until:
        log_args.append(f"--until={until}")

    raw_log = run_git(top, log_args)
    if not raw_log.strip():
        raise SystemExit("Aucun commit trouvé avec ces critères.")

    commits: list[dict] = []
    idx_map: dict[str, int] = {}
    parents_map: dict[str, list[str]] = {}
    commit_by_hash: dict[str, dict] = {}

    cur: dict | None = None
    expect_header = False

    for line in raw_log.splitlines():
        if line == "__COMMIT__":
            expect_header = True
            continue
        if expect_header:
            expect_header = False
            parts = line.split("\x00", 5)
            h, p_str, an, ae, at_str, subj = parts
            parents = p_str.split() if p_str else []
            ts = int(at_str) if at_str else 0
            cur = {
                "hash": h,
                "parents": parents,
                "raw_name": an,
                "email": ae,
                "ts": ts,
                "subject": subj,
                "added": 0,
                "deleted": 0,
                "files": [],
                "is_merge": len(parents) > 1,
            }
            idx_map[h] = len(commits)
            parents_map[h] = parents
            commit_by_hash[h] = cur
            commits.append(cur)
        elif line and cur is not None:
            tab_parts = line.split("\t", 2)
            if len(tab_parts) == 3:
                a_s, d_s, fname = tab_parts
                if a_s != "-":
                    cur["added"] += int(a_s)
                if d_s != "-":
                    cur["deleted"] += int(d_s)
                cur["files"].append(fname)

    # Choisir le meilleur nom d'affichage par clé normalisée (le plus fréquent, tie-break mixed-case)
    name_counts: dict[str, Counter[str]] = defaultdict(Counter)
    identities_by_key: dict[str, set[str]] = defaultdict(set)
    for c in commits:
        disp = resolve_display(c["raw_name"])
        key = normalize_key(c["raw_name"])
        name_counts[key][disp] += 1
        identities_by_key[key].add(f"{c['raw_name']} <{c['email']}>")

    display_name: dict[str, str] = {}
    for key, counter in name_counts.items():
        # Préfère le nom le plus fréquent, puis celui avec des minuscules/majuscules mixtes
        best = max(
            counter.items(),
            key=lambda kv: (kv[1], not kv[0].isupper(), not kv[0].islower(), kv[0]),
        )[0]
        display_name[key] = best

    # 2. Branches actives (locales & distantes) + tags
    refs_raw = run_git(
        top,
        [
            "for-each-ref",
            "--format=%(refname)\t%(symref)\t%(objectname)",
            "refs/heads",
            "refs/remotes",
        ],
    )
    local_branches: dict[str, str] = {}
    remote_branches: dict[str, str] = {}
    active_branches: dict[str, str] = {}  # logical_name -> tip_hash

    for line in refs_raw.splitlines():
        if not line:
            continue
        refname, symref, obj = line.split("\t", 2)
        if symref:
            continue  # Ignore origin/HEAD
        if refname.startswith("refs/heads/"):
            bname = refname[len("refs/heads/") :]
            local_branches[bname] = obj
            active_branches[bname] = obj
        elif refname.startswith("refs/remotes/"):
            rest = refname[len("refs/remotes/") :]
            if "/" in rest:
                _, bname = rest.split("/", 1)
            else:
                bname = rest
            remote_branches[rest] = obj
            active_branches.setdefault(bname, obj)

    tags_raw = run_git(top, ["tag", "--list"])
    total_tags = len([t for t in tags_raw.splitlines() if t.strip()])

    try:
        current_branch = run_git(top, ["rev-parse", "--abbrev-ref", "HEAD"]).strip()
    except RuntimeError:
        current_branch = "-"

    # 3. Détection & attribution des branches créées (actives + historiques via merges)
    branch_creator: dict[str, str] = {}
    all_detected_branches: set[str] = set(active_branches.keys())
    merged_branch_names: set[str] = set()

    # A. Branches fusionnées dans les messages de merge (ordre chronologique: du plus ancien au plus récent)
    for c in reversed(commits):
        if not c["is_merge"] or len(c["parents"]) < 2:
            continue
        src_branch, tgt_branch = extract_branch_from_merge_subject(c["subject"])
        if tgt_branch and tgt_branch not in BASE_BRANCH_NAMES:
            all_detected_branches.add(tgt_branch)
        if not src_branch:
            continue
        # Ignorer les merges de synchronisation (ex: Merge branch 'main' into feat/x)
        if src_branch.lower() in BASE_BRANCH_NAMES:
            continue

        all_detected_branches.add(src_branch)
        merged_branch_names.add(src_branch)
        if src_branch in branch_creator:
            continue

        p1, p2 = c["parents"][0], c["parents"][1]
        excl = exclusive_commits([p1], [p2], idx_map, parents_map)
        if excl:
            # Premier commit de la branche (le plus ancien)
            creator_commit = min(
                (commit_by_hash[h] for h in excl),
                key=lambda cm: (cm["ts"], -idx_map[cm["hash"]]),
            )
            creator_key = normalize_key(creator_commit["raw_name"])
        else:
            creator_key = normalize_key(c["raw_name"])
        branch_creator[src_branch] = creator_key

    # B. Branches actives
    # Branche racine (main/master) -> auteur du commit racine
    root_commits = [c for c in commits if not c["parents"]]
    root_creator_key = (
        normalize_key(min(root_commits, key=lambda cm: cm["ts"])["raw_name"])
        if root_commits
        else None
    )

    for bname, tip_hash in active_branches.items():
        if bname in branch_creator:
            continue
        if tip_hash not in commit_by_hash:
            continue
        if bname.lower() in ("main", "master"):
            if root_creator_key:
                branch_creator[bname] = root_creator_key
            continue

        # Exclure les autres branches de base pour trouver les commits propres à cette branche
        other_bases = [
            h
            for name, h in active_branches.items()
            if name != bname and name.lower() in BASE_BRANCH_NAMES
        ]
        excl = exclusive_commits(other_bases, [tip_hash], idx_map, parents_map) if other_bases else []
        if excl:
            creator_commit = min(
                (commit_by_hash[h] for h in excl),
                key=lambda cm: (cm["ts"], -idx_map[cm["hash"]]),
            )
            creator_key = normalize_key(creator_commit["raw_name"])
        else:
            creator_key = normalize_key(commit_by_hash[tip_hash]["raw_name"])
        branch_creator[bname] = creator_key

    author_branches: dict[str, set[str]] = defaultdict(set)
    for bname, creator_key in branch_creator.items():
        author_branches[creator_key].add(bname)

    # 4. Agrégation des stats par auteur et globales
    authors: dict[str, dict] = {}
    global_files: set[str] = set()
    global_days: set[str] = set()
    weekday_counts: Counter[int] = Counter()
    hour_counts: Counter[int] = Counter()

    total_commits = 0
    total_merges = 0
    total_added = 0
    total_deleted = 0
    first_ts_global = None
    last_ts_global = None
    biggest_commit = None

    for c in commits:
        if exclude_merges and c["is_merge"]:
            continue

        key = normalize_key(c["raw_name"])
        if key not in authors:
            authors[key] = {
                "name": display_name[key],
                "commits": 0,
                "merges": 0,
                "added": 0,
                "deleted": 0,
                "first_ts": c["ts"],
                "last_ts": c["ts"],
                "files": set(),
                "days": set(),
                "identities": len(identities_by_key[key]),
                "branches": author_branches.get(key, set()),
            }

        a = authors[key]
        a["commits"] += 1
        if c["is_merge"]:
            a["merges"] += 1
            total_merges += 1
        a["added"] += c["added"]
        a["deleted"] += c["deleted"]
        if c["ts"] < a["first_ts"]:
            a["first_ts"] = c["ts"]
        if c["ts"] > a["last_ts"]:
            a["last_ts"] = c["ts"]
        a["files"].update(c["files"])

        dt = datetime.fromtimestamp(c["ts"])
        day_str = dt.strftime("%Y-%m-%d")
        a["days"].add(day_str)

        total_commits += 1
        total_added += c["added"]
        total_deleted += c["deleted"]
        global_files.update(c["files"])
        global_days.add(day_str)
        weekday_counts[dt.weekday()] += 1
        hour_counts[dt.hour] += 1

        if first_ts_global is None or c["ts"] < first_ts_global:
            first_ts_global = c["ts"]
        if last_ts_global is None or c["ts"] > last_ts_global:
            last_ts_global = c["ts"]

        changed = c["added"] + c["deleted"]
        if not c["is_merge"] and (biggest_commit is None or changed > biggest_commit["changed"]):
            biggest_commit = {
                "hash": c["hash"][:7],
                "author": display_name[key],
                "changed": changed,
                "subject": c["subject"],
            }

    rows = []
    for key, a in authors.items():
        changed = a["added"] + a["deleted"]
        avg_lines = changed / a["commits"] if a["commits"] else 0.0
        span = a["last_ts"] - a["first_ts"]
        freq_sec = span / (a["commits"] - 1) if a["commits"] > 1 and span > 0 else -1.0
        rows.append(
            {
                "name": a["name"],
                "commits": a["commits"],
                "merges": a["merges"],
                "added": a["added"],
                "deleted": a["deleted"],
                "changed": changed,
                "first_ts": a["first_ts"],
                "last_ts": a["last_ts"],
                "avg_lines": avg_lines,
                "freq_sec": freq_sec,
                "branches": len(a["branches"]),
                "branch_list": sorted(a["branches"]),
                "files": len(a["files"]),
                "active_days": len(a["days"]),
                "pct_commits": (a["commits"] / total_commits * 100.0) if total_commits else 0.0,
                "pct_lines": (changed / (total_added + total_deleted) * 100.0)
                if (total_added + total_deleted)
                else 0.0,
                "identities": a["identities"],
            }
        )

    global_span = (
        (last_ts_global - first_ts_global)
        if (first_ts_global is not None and last_ts_global is not None)
        else 0
    )
    global_freq = (
        global_span / (total_commits - 1) if total_commits > 1 and global_span > 0 else -1.0
    )

    weekdays_fr = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]
    top_day = weekdays_fr[weekday_counts.most_common(1)[0][0]] if weekday_counts else "-"
    top_hour_val = hour_counts.most_common(1)[0][0] if hour_counts else None
    top_hour = f"{top_hour_val:02d}h-{top_hour_val + 1:02d}h" if top_hour_val is not None else "-"

    summary = {
        "repo": top,
        "current_branch": current_branch,
        "raw_identities": sum(len(v) for v in identities_by_key.values()),
        "authors_count": len(rows),
        "total_commits": total_commits,
        "total_merges": total_merges,
        "total_added": total_added,
        "total_deleted": total_deleted,
        "total_changed": total_added + total_deleted,
        "net_lines": total_added - total_deleted,
        "avg_lines_per_commit": (total_added + total_deleted) / total_commits if total_commits else 0.0,
        "first_ts": first_ts_global or 0,
        "last_ts": last_ts_global or 0,
        "span_sec": global_span,
        "freq_sec": global_freq,
        "active_days": len(global_days),
        "files_touched": len(global_files),
        "local_branches": len(local_branches),
        "remote_branches": len(remote_branches),
        "active_unique_branches": len(active_branches),
        "merged_branches_detected": len(merged_branch_names),
        "total_branches_created": len(all_detected_branches),
        "tags": total_tags,
        "top_day": top_day,
        "top_hour": top_hour,
        "biggest_commit": biggest_commit,
    }

    return {"rows": rows, "summary": summary}


def sort_rows(rows: list[dict], sort_by: str) -> list[dict]:
    key_map = {
        "commits": lambda r: (-r["commits"], -r["changed"], r["name"].lower()),
        "lines": lambda r: (-r["changed"], -r["commits"], r["name"].lower()),
        "added": lambda r: (-r["added"], -r["commits"], r["name"].lower()),
        "deleted": lambda r: (-r["deleted"], -r["commits"], r["name"].lower()),
        "avg": lambda r: (-r["avg_lines"], -r["commits"], r["name"].lower()),
        "branches": lambda r: (-r["branches"], -r["commits"], r["name"].lower()),
        "files": lambda r: (-r["files"], -r["commits"], r["name"].lower()),
        "first": lambda r: (r["first_ts"], r["name"].lower()),
        "last": lambda r: (-r["last_ts"], r["name"].lower()),
        "name": lambda r: (r["name"].lower(),),
    }
    return sorted(rows, key=key_map[sort_by])


def truncate_text(text: str, max_len: int | None) -> str:
    if max_len is None or len(text) <= max_len:
        return text
    if max_len <= 1:
        return text[:max_len]
    return text[: max_len - 1] + "…"


def render_table(
    rows: list[dict],
    summary: dict,
    use_color: bool,
    short_dates: bool,
    term_width: int | None = None,
) -> str:
    BOLD = "\033[1m" if use_color else ""
    DIM = "\033[2m" if use_color else ""
    CYAN = "\033[36m" if use_color else ""
    GREEN = "\033[32m" if use_color else ""
    RED = "\033[31m" if use_color else ""
    YELLOW = "\033[33m" if use_color else ""
    RESET = "\033[0m" if use_color else ""

    ALL_COLS = [
        "author",
        "commits",
        "pct",
        "changed",
        "pct_lines",
        "delta",
        "first",
        "last",
        "avg",
        "freq",
        "branches",
        "files",
        "days",
    ]
    ALIGN_RIGHT = {
        "author": False,
        "commits": True,
        "pct": True,
        "changed": True,
        "pct_lines": True,
        "delta": True,
        "first": False,
        "last": False,
        "avg": True,
        "freq": True,
        "branches": True,
        "files": True,
        "days": True,
    }
    HEADER_FULL = {
        "author": "Auteur",
        "commits": "Commits",
        "pct": "% com.",
        "changed": "Lignes chg.",
        "pct_lines": "% proj.",
        "delta": "+Ajout / -Suppr",
        "first": "1er commit",
        "last": "Dernier commit",
        "avg": "Moy. lig/commit",
        "freq": "1 com / ...",
        "branches": "Branches",
        "files": "Fichiers",
        "days": "Jours",
    }
    HEADER_COMPACT = {
        "author": "Auteur",
        "commits": "Commits",
        "pct": "% com.",
        "changed": "Lignes chg.",
        "pct_lines": "% proj.",
        "delta": "+Ajout/-Suppr",
        "first": "1er commit",
        "last": "Dernier commit",
        "avg": "Moy. lig/com",
        "freq": "1 com / ...",
        "branches": "Branches",
        "files": "Fichiers",
        "days": "Jours",
    }
    HEADER_TIGHT = {
        "author": "Auteur",
        "commits": "Com.",
        "pct": "%c",
        "changed": "Lignes",
        "pct_lines": "% pr.",
        "delta": "+/-",
        "first": "1er",
        "last": "Dernier",
        "avg": "Lig/com",
        "freq": "Fréq.",
        "branches": "Br.",
        "files": "Fich.",
        "days": "J.",
    }

    def build_layout(
        cols: list[str],
        date_mode: str,
        header_map: dict[str, str],
        compact_delta: bool,
        max_author_len: int | None = None,
    ) -> tuple[list[str], list[str], list[list[str]], list[list[str]], list[str], list[str], list[int], int]:
        headers = [header_map[c] for c in cols]
        sep_delta = "/" if compact_delta else " / "

        def make_cells(entry: dict, is_total: bool) -> tuple[list[str], list[str]]:
            plain: list[str] = []
            colored: list[str] = []
            for col in cols:
                if col == "author":
                    raw_n = (
                        f"TOTAL ({entry['authors_count']})" if is_total else entry["name"]
                    )
                    val = truncate_text(raw_n, max_author_len)
                    plain.append(val)
                    colored.append(f"{BOLD}{val}{RESET}")
                elif col == "commits":
                    val = fmt_int(entry["total_commits"] if is_total else entry["commits"])
                    plain.append(val)
                    colored.append(f"{BOLD if is_total else ''}{CYAN}{val}{RESET}")
                elif col == "pct":
                    val = "100%" if is_total else f"{entry['pct_commits']:.1f}%"
                    plain.append(val)
                    colored.append(f"{BOLD}{val}{RESET}" if is_total else val)
                elif col == "changed":
                    val = fmt_int(entry["total_changed"] if is_total else entry["changed"])
                    plain.append(val)
                    colored.append(f"{BOLD if is_total else ''}{YELLOW}{val}{RESET}")
                elif col == "pct_lines":
                    if is_total:
                        val = "100%" if entry["total_changed"] else "0%"
                    else:
                        val = f"{entry['pct_lines']:.1f}%"
                    plain.append(val)
                    colored.append(f"{BOLD}{val}{RESET}" if is_total else val)
                elif col == "delta":
                    add_v = fmt_int(entry["total_added"] if is_total else entry["added"])
                    del_v = fmt_int(entry["total_deleted"] if is_total else entry["deleted"])
                    plain.append(f"+{add_v}{sep_delta}-{del_v}")
                    b = BOLD if is_total else ""
                    colored.append(f"{b}{GREEN}+{add_v}{RESET}{sep_delta}{b}{RED}-{del_v}{RESET}")
                elif col == "first":
                    val = fmt_ts(entry["first_ts"], mode=date_mode)
                    plain.append(val)
                    colored.append(f"{BOLD}{val}{RESET}" if is_total else val)
                elif col == "last":
                    val = fmt_ts(entry["last_ts"], mode=date_mode)
                    plain.append(val)
                    colored.append(f"{BOLD}{val}{RESET}" if is_total else val)
                elif col == "avg":
                    avg_v = entry["avg_lines_per_commit"] if is_total else entry["avg_lines"]
                    val = f"{avg_v:.1f}"
                    plain.append(val)
                    colored.append(f"{BOLD}{val}{RESET}" if is_total else val)
                elif col == "freq":
                    val = fmt_duration(entry["freq_sec"])
                    plain.append(val)
                    colored.append(f"{BOLD}{val}{RESET}" if is_total else val)
                elif col == "branches":
                    val = fmt_int(
                        entry["total_branches_created"] if is_total else entry["branches"]
                    )
                    plain.append(val)
                    colored.append(f"{BOLD}{val}{RESET}" if is_total else val)
                elif col == "files":
                    val = fmt_int(entry["files_touched"] if is_total else entry["files"])
                    plain.append(val)
                    colored.append(f"{BOLD}{val}{RESET}" if is_total else val)
                elif col == "days":
                    val = fmt_int(entry["active_days"])
                    plain.append(val)
                    colored.append(f"{BOLD}{val}{RESET}" if is_total else val)
            return plain, colored

        table_plain: list[list[str]] = []
        table_color: list[list[str]] = []
        for r in rows:
            p, c = make_cells(r, is_total=False)
            table_plain.append(p)
            table_color.append(c)

        total_plain, total_color = make_cells(summary, is_total=True)

        widths = [len(h) for h in headers]
        for row in [*table_plain, total_plain]:
            for i, cell in enumerate(row):
                if len(cell) > widths[i]:
                    widths[i] = len(cell)
        total_w = sum(w + 3 for w in widths) + 1
        return cols, headers, table_plain, table_color, total_plain, total_color, widths, total_w

    base_date_mode = "short" if short_dates else "full"
    candidates: list[tuple[list[str], str, dict[str, str], bool]] = [
        (ALL_COLS, base_date_mode, HEADER_FULL, False),
        (ALL_COLS, "short", HEADER_COMPACT, True),
        (ALL_COLS, "short", HEADER_TIGHT, True),
    ]
    # Retirer progressivement les colonnes secondaires si le terminal est plus étroit
    drop_order = ["days", "files", "pct", "delta", "freq"]
    cur_cols = list(ALL_COLS)
    for drop_col in drop_order:
        cur_cols = [c for c in cur_cols if c != drop_col]
        candidates.append((list(cur_cols), "short", HEADER_TIGHT, True))
    candidates.append((list(cur_cols), "mini", HEADER_TIGHT, True))

    chosen = build_layout(*candidates[0])
    if term_width is not None:
        fitted = None
        for cand in candidates:
            layout = build_layout(*cand)
            if layout[-1] <= term_width:
                fitted = layout
                break
        if fitted is not None:
            chosen = fitted
        else:
            # Même la version minimale dépasse : tronquer la colonne Auteur pour tenir dans term_width
            last_cols, last_date, last_hdr, last_delta = candidates[-1]
            base_layout = build_layout(last_cols, last_date, last_hdr, last_delta)
            author_w = base_layout[6][0]
            overflow = base_layout[-1] - term_width
            new_author_w = max(8, author_w - overflow)
            chosen = build_layout(
                last_cols, last_date, last_hdr, last_delta, max_author_len=new_author_w
            )
            # Dernier recours si terminal extrêmement étroit (< ~60 cols) : retirer Branches aussi
            if chosen[-1] > term_width and "branches" in last_cols:
                tiny_cols = [c for c in last_cols if c != "branches"]
                base_tiny = build_layout(tiny_cols, last_date, last_hdr, last_delta)
                tiny_overflow = base_tiny[-1] - term_width
                tiny_author_w = max(8, base_tiny[6][0] - max(0, tiny_overflow))
                chosen = build_layout(
                    tiny_cols, last_date, last_hdr, last_delta, max_author_len=tiny_author_w
                )

    active_cols, headers, table_plain, table_color, total_plain, total_color, widths, _ = chosen
    align_right = [ALIGN_RIGHT[c] for c in active_cols]

    def make_sep(left: str, mid: str, right: str) -> str:
        return left + mid.join("─" * (w + 2) for w in widths) + right

    def format_row(plain_cells: list[str], color_cells: list[str]) -> str:
        parts = []
        for i, (p, c) in enumerate(zip(plain_cells, color_cells)):
            pad = " " * (widths[i] - len(p))
            cell = f"{pad}{c}" if align_right[i] else f"{c}{pad}"
            parts.append(f" {cell} ")
        return "│" + "│".join(parts) + "│"

    out: list[str] = []
    repo_name = os.path.basename(summary["repo"]) or summary["repo"]
    out.append(
        f"{BOLD}Statistiques Git — {CYAN}{repo_name}{RESET} "
        f"{DIM}({summary['repo']} | HEAD: {summary['current_branch']}){RESET}"
    )
    out.append(make_sep("┌", "┬", "┐"))
    out.append(format_row(headers, [f"{BOLD}{h}{RESET}" for h in headers]))
    out.append(make_sep("├", "┼", "┤"))
    for p_row, c_row in zip(table_plain, table_color):
        out.append(format_row(p_row, c_row))
    out.append(make_sep("├", "┼", "┤"))
    out.append(format_row(total_plain, total_color))
    out.append(make_sep("└", "┴", "┘"))

    # Résumé des statistiques importantes
    out.append("")
    out.append(f"{BOLD}Résumé & statistiques importantes :{RESET}")
    out.append(
        f"  • Identités fusionnées : {BOLD}{summary['raw_identities']}{RESET} emails/noms "
        f"-> {BOLD}{summary['authors_count']}{RESET} auteurs uniques"
    )
    out.append(
        f"  • Commits & Merges     : {BOLD}{fmt_int(summary['total_commits'])}{RESET} commits "
        f"(dont {fmt_int(summary['total_merges'])} merges et "
        f"{fmt_int(summary['total_commits'] - summary['total_merges'])} commits directs)"
    )
    net = summary["net_lines"]
    net_str = f"{'+' if net >= 0 else '-'}{fmt_int(abs(net))}"
    out.append(
        f"  • Volume de code       : {BOLD}{fmt_int(summary['total_changed'])}{RESET} lignes changées "
        f"({GREEN}+{fmt_int(summary['total_added'])}{RESET} / {RED}-{fmt_int(summary['total_deleted'])}{RESET}, "
        f"net : {net_str} lignes) sur {BOLD}{fmt_int(summary['files_touched'])}{RESET} fichiers"
    )
    out.append(
        f"  • Branches créées      : {BOLD}{summary['total_branches_created']}{RESET} branches détectées "
        f"({summary['active_unique_branches']} actives [{summary['local_branches']} locales, "
        f"{summary['remote_branches']} distantes], {summary['merged_branches_detected']} fusionnées dans l'historique)"
        + (f" | Tags : {summary['tags']}" if summary["tags"] else "")
    )
    avg_per_day = (
        summary["total_commits"] / summary["active_days"] if summary["active_days"] else 0.0
    )
    out.append(
        f"  • Rythme & activité    : durée {BOLD}{fmt_duration(summary['span_sec'])}{RESET}, "
        f"{BOLD}{summary['active_days']}{RESET} jours actifs ({avg_per_day:.2f} commits/jour actif), "
        f"1 commit tous les {BOLD}{fmt_duration(summary['freq_sec'])}{RESET}"
    )
    out.append(
        f"  • Pic d'activité       : {BOLD}{summary['top_day']}{RESET} vers {BOLD}{summary['top_hour']}{RESET}"
    )
    if summary["biggest_commit"]:
        bc = summary["biggest_commit"]
        subj = bc["subject"][:55] + ("…" if len(bc["subject"]) > 55 else "")
        out.append(
            f"  • Plus gros commit     : {CYAN}{bc['hash']}{RESET} par {BOLD}{bc['author']}{RESET} "
            f"({YELLOW}{fmt_int(bc['changed'])}{RESET} lignes) — {DIM}{subj}{RESET}"
        )

    return "\n".join(out)


def render_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "auteur",
            "commits",
            "merges",
            "pct_commits",
            "lignes_changees",
            "pct_lignes",
            "lignes_ajoutees",
            "lignes_supprimees",
            "premier_commit",
            "dernier_commit",
            "moyenne_lignes_par_commit",
            "frequence_secondes",
            "frequence",
            "branches_creees",
            "fichiers_touches",
            "jours_actifs",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                r["name"],
                r["commits"],
                r["merges"],
                f"{r['pct_commits']:.2f}",
                r["changed"],
                f"{r['pct_lines']:.2f}",
                r["added"],
                r["deleted"],
                fmt_ts(r["first_ts"]),
                fmt_ts(r["last_ts"]),
                f"{r['avg_lines']:.2f}",
                int(round(r["freq_sec"])) if r["freq_sec"] >= 0 else "",
                fmt_duration(r["freq_sec"]),
                r["branches"],
                r["files"],
                r["active_days"],
            ]
        )
    return buf.getvalue().rstrip("\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Affiche un tableau complet et rapide des statistiques Git par auteur."
    )
    parser.add_argument(
        "repo",
        nargs="?",
        default=".",
        help="Chemin vers le dépôt Git (par défaut : répertoire courant)",
    )
    parser.add_argument(
        "--sort",
        choices=["commits", "lines", "added", "deleted", "avg", "branches", "files", "first", "last", "name"],
        default="commits",
        help="Colonne de tri du tableau (défaut : commits)",
    )
    parser.add_argument("--branch", help="Analyser uniquement une branche/référence donnée (défaut : --all)")
    parser.add_argument("--since", help="Date de début (ex: '2026-01-01' ou '30 days ago')")
    parser.add_argument("--until", help="Date de fin (ex: '2026-12-31')")
    parser.add_argument("--no-merges", action="store_true", help="Exclure les commits de merge des stats")
    parser.add_argument(
        "--case-sensitive",
        action="store_true",
        help="Ne pas fusionner les noms qui ne diffèrent que par la casse (ex: Qian vs QIAN)",
    )
    parser.add_argument(
        "--alias",
        action="append",
        default=[],
        metavar="ANCIEN=NOUVEAU",
        help="Fusionner un pseudo vers un nom cible (répétable, ex: --alias 'coco=Corentin Bussiere')",
    )
    parser.add_argument("--short-dates", action="store_true", help="Afficher les dates au format AAAA-MM-JJ")
    parser.add_argument("--width", type=int, help="Forcer la largeur maximale du tableau (auto-détectée sur TTY)")
    parser.add_argument("--csv", action="store_true", help="Exporter le tableau au format CSV")
    parser.add_argument("--json", action="store_true", help="Exporter les données au format JSON")
    parser.add_argument("--no-color", action="store_true", help="Désactiver les couleurs ANSI")

    args = parser.parse_args()

    aliases: dict[str, str] = {}
    for item in args.alias:
        if "=" not in item:
            raise SystemExit(f"Format d'alias invalide '{item}' (attendu : ANCIEN=NOUVEAU)")
        k, v = item.split("=", 1)
        aliases[k] = v

    data = collect_stats(
        repo=args.repo,
        ref=args.branch,
        since=args.since,
        until=args.until,
        case_sensitive=args.case_sensitive,
        aliases=aliases,
        exclude_merges=args.no_merges,
    )
    rows = sort_rows(data["rows"], args.sort)

    if args.json:
        print(json.dumps({"summary": data["summary"], "authors": rows}, indent=2, ensure_ascii=False))
    elif args.csv:
        print(render_csv(rows))
    else:
        use_color = sys.stdout.isatty() and not args.no_color
        term_width = args.width
        if term_width is None and sys.stdout.isatty():
            term_width = shutil.get_terminal_size((120, 40)).columns
        print(
            render_table(
                rows,
                data["summary"],
                use_color=use_color,
                short_dates=args.short_dates,
                term_width=term_width,
            )
        )


if __name__ == "__main__":
    main()
