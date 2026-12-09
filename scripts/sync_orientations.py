"""Sync orientation and information-session schedules from organizer calendars.

Sources are configured in sources/orientation-sources.json. Each run updates the
orientation list in directory-data.json and writes orientation-sync-status.json.
A source that fails keeps its last good listings for maxStaleDays; see DIRECTORY-DATA.md.

  python3 scripts/sync_orientations.py                 # daily sync
  python3 scripts/sync_orientations.py --only fwdb-pasadena --dry-run
  python3 scripts/sync_orientations.py --check         # exit 1 when a person needs to act
  python3 scripts/sync_orientations.py --accept watch-unity-council
"""
import argparse
import json
import os
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

from orientations import pipeline  # noqa: E402
from orientations.adapters import PACIFIC  # noqa: E402
from orientations.centers import load_centers  # noqa: E402
from orientations.http import site  # noqa: E402
from orientations.registry import REGISTRY, load_registry  # noqa: E402


def write_json(path, data):
    """Replace the file only after the complete document is on disk."""
    scratch = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False,
                                         suffix=".tmp") as file:
            scratch = Path(file.name)
            json.dump(data, file, indent=2, ensure_ascii=False, allow_nan=False)
            file.write("\n")
        os.replace(scratch, path)
    finally:
        if scratch is not None:
            scratch.unlink(missing_ok=True)


def read_status(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def describe_datasets(status, snapshot, datasets_path, root, today):
    """Publish the non-calendar data sources next to the calendar sources, with record counts."""
    try:
        centers = snapshot["centers"] if isinstance(snapshot.get("centers"), list) else load_centers(root)
    except (OSError, ValueError):
        centers = []
    by_id = {str(center["id"]): center for center in centers}
    by_site = {}
    for center in centers:
        if center.get("website") and center.get("county"):
            by_site.setdefault(site(urlsplit(center["website"]).hostname), center["county"])
    day = today.isoformat()
    staff = [r for r in snapshot.get("orientations", []) if not r.get("sourceId")
             and (r.get("date") or r.get("through") or "9999") >= day and r.get("type") != "Organizer calendar"]
    counts = {"careeronestop-centers": len(centers), "workbook-programs": len(snapshot.get("programs") or []),
              "workbook-orientations": len(staff)}
    if datasets_path.exists():
        entries = json.loads(datasets_path.read_text(encoding="utf-8")).get("datasets", [])
        status["datasets"] = [dict(entry, records=counts.get(entry["id"])) for entry in entries]
    listings = {r["id"]: r for r in snapshot.get("orientations", [])}
    for state in status.get("sources", {}).values():
        if state.get("county"):
            continue
        counties = [by_id[c]["county"] for c in state.get("centerIds", []) if c in by_id and by_id[c].get("county")]
        counties += [listings[i]["county"] for i in state.get("backsListings", []) if listings.get(i, {}).get("county")]
        counties += [by_site[host] for host in [site(urlsplit(state.get("url") or "").hostname)] if host in by_site]
        if counties:
            state["county"] = counties[0]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", type=Path, default=Path("directory-data.json"))
    parser.add_argument("--status", type=Path, help="defaults to orientation-sync-status.json next to --file")
    parser.add_argument("--sources", type=Path, default=REGISTRY)
    parser.add_argument("--today", type=date.fromisoformat, default=datetime.now(PACIFIC).date())
    parser.add_argument("--only", action="append", metavar="SOURCE", help="sync only this source (repeatable)")
    parser.add_argument("--dry-run", action="store_true", help="fetch and report without writing files")
    parser.add_argument("--check", action="store_true",
                        help="health check only: exit 1 when a source failed twice, went stale or a watched page changed")
    parser.add_argument("--accept", action="append", metavar="SOURCE",
                        help="accept the current text of a watched page after reviewing it")
    parser.add_argument("--report", type=Path, help="also write the Markdown report to this file")
    args = parser.parse_args(argv)
    status_path = args.status or args.file.with_name("orientation-sync-status.json")
    sources, _ = load_registry(args.sources)
    status = read_status(status_path)
    now = datetime.now(timezone.utc)

    if args.accept:
        for sid in args.accept:
            pipeline.accept_watch(status, sid, now)
            print(f"{sid}: accepted the current page text")
        write_json(status_path, status)
        return 0

    if args.check:
        from publish_map import problems as publishing_problems
        issues = pipeline.problems(status, sources, args.today) + publishing_problems(status, args.today)
        report = pipeline.markdown(status, sources, args.today, issues)
        print(report)
        if args.report:
            args.report.write_text(report, encoding="utf-8")
        return 1 if issues else 0

    unknown = set(args.only or []) - {s["id"] for s in sources}
    if unknown:
        parser.error(f"unknown source: {', '.join(sorted(unknown))}")
    snapshot = json.loads(args.file.read_text(encoding="utf-8"))
    candidates_path = args.sources.with_name("orientation-candidates.json")
    candidates = (json.loads(candidates_path.read_text(encoding="utf-8")).get("candidates", [])
                  if candidates_path.exists() else None)
    pipeline.refresh(snapshot, status, sources, args.today, now=now, only=set(args.only or []) or None,
                     candidates=candidates)
    describe_datasets(status, snapshot, args.sources.with_name("datasets.json"), args.file.resolve().parent,
                      args.today)
    report = pipeline.markdown(status, sources, args.today, pipeline.problems(status, sources, args.today))
    if args.report:
        args.report.write_text(report, encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            summary.write(report)
    if args.dry_run:
        print(report)
        return 0
    write_json(args.file, snapshot)
    write_json(status_path, status)
    return 0


if __name__ == "__main__":
    sys.exit(main())
