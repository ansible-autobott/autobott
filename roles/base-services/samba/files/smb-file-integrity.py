#!/usr/bin/env python3
"""Find (and optionally fix) file names that cause trouble on Samba shares.

Run it on the Samba server. The shares come from "testparm -s".

  dot at end / space at end   SMB does not allow these. Fix: remove them.
  replacement character       U+F020-U+F029, stored by a client instead of a
                              character such as : or ?. Fix: restore the real
                              one. Only fixed when the share uses catia.
  forbidden character         A real " * : < > ? \\ | on a share without catia.
                              Never renamed: enabling catia is the fix.

Default is a dry run. Use --fix to rename.
"""
import argparse
import os
import subprocess
import sys

REPLACED = {0xF020: '"', 0xF021: "*", 0xF022: ":", 0xF023: "<", 0xF024: ">",
            0xF025: "?", 0xF026: "\\", 0xF027: "|", 0xF028: " ", 0xF029: "."}
DOTS = ".\uf029"
SPACES = " \uf028"
FORBIDDEN = set('"*:<>?\\|')


def show(text):
    """Printable form: replacement characters are written as [U+F022]."""
    text = "".join(f"[U+{ord(c):04X}]" if ord(c) in REPLACED else c for c in text)
    return text.encode("utf-8", "backslashreplace").decode()


def read_shares():
    try:
        out = subprocess.run(["testparm", "-s"], stdin=subprocess.DEVNULL, check=True,
                             capture_output=True, text=True).stdout
    except (OSError, subprocess.CalledProcessError) as err:
        sys.exit(f"cannot read the Samba config with testparm: {err}")
    sections, current = {}, None
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            current = sections.setdefault(line[1:-1], {})
        elif "=" in line and current is not None:
            key, value = line.split("=", 1)
            current[key.strip().lower()] = value.strip()
    default_vfs = sections.pop("global", {}).get("vfs objects", "")
    return [(name, conf["path"], "catia" in conf.get("vfs objects", default_vfs).split())
            for name, conf in sections.items()
            if conf.get("path") and conf.get("printable", "no").lower() != "yes"]


def check(name, catia, only):
    """Return (problems, new_name, note)."""
    problems, note = [], ""
    stem = name.rstrip(DOTS + SPACES)
    tail = name[len(stem):]
    new_stem, new_tail = stem, tail
    if tail and "end" in only:
        problems.append("dot at end" if tail[-1] in DOTS else "space at end")
        new_tail = ""
    if "char" in only:
        if any(ord(c) in REPLACED for c in stem):
            problems.append("replacement character")
            if catia:
                new_stem = stem.translate(REPLACED)
            else:
                note = "replacement character kept, catia is off"
        if not catia and FORBIDDEN & set(stem):
            problems.append("forbidden character")
            note = note or "forbidden character kept, enable catia instead"
    return problems, new_stem + new_tail, note


def scan(name, path, catia, args, total):
    print("=" * 80)
    print(f"SHARE: {name}\nPATH:  {path}\nCATIA: {'on' if catia else 'off'}")
    print("=" * 80)
    if not os.path.isdir(path):
        print("ERROR: the path is not a readable directory\n")
        total["errors"] += 1
        return

    def on_error(err):
        print(f"[cannot read]: {show(str(err.filename))}")
        total["errors"] += 1

    found = 0
    # Bottom-up, so children are renamed before their parent directory.
    for base, dirs, files in os.walk(path, topdown=False, onerror=on_error):
        if ".zfs" in os.path.relpath(base, path).split(os.sep):
            continue
        for entry in sorted(dirs + files):
            problems, new, note = check(entry, catia, args.only)
            if not problems:
                continue
            found += 1
            src, dst = os.path.join(base, entry), os.path.join(base, new)
            print(f"[{', '.join(problems)}]: {show(src)}")
            if note:
                print(f"    note: {note}")
            if new == entry:
                total["skipped"] += 1
            elif not new:
                print("    SKIPPED: no name would be left")
                total["skipped"] += 1
            elif os.path.lexists(dst):
                print(f"    SKIPPED: target exists: {show(dst)}")
                total["skipped"] += 1
            elif not args.fix:
                print(f"    would rename to: {show(new)}")
                total["renames"] += 1
            else:
                try:
                    os.rename(src, dst)
                except OSError as err:
                    print(f"    FAILED: {err.strerror}")
                    total["errors"] += 1
                else:
                    print(f"    FIXED, renamed to: {show(new)}")
                    total["renames"] += 1
    total["found"] += found
    print(f"{found} problem name(s)\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fix", action="store_true", help="rename the files (default: dry run)")
    parser.add_argument("--share", action="append", help="only this share, can be repeated")
    parser.add_argument("--only", choices=["end", "char"],
                        help="only dots/spaces at the end, or only special characters")
    args = parser.parse_args()
    args.only = [args.only] if args.only else ["end", "char"]

    shares = read_shares()
    if args.share:
        unknown = set(args.share) - {s[0] for s in shares}
        if unknown:
            sys.exit(f"unknown share: {', '.join(sorted(unknown))}")
        shares = [s for s in shares if s[0] in args.share]

    print(f"MODE: {'FIX' if args.fix else 'DRY RUN, nothing is changed'}\n")
    total = dict.fromkeys(("found", "renames", "skipped", "errors"), 0)
    for share in shares:
        scan(*share, args, total)
    print(f"TOTAL: {total['found']} found, {total['renames']} "
          f"{'fixed' if args.fix else 'would be fixed'}, "
          f"{total['skipped']} skipped, {total['errors']} error(s)")
    return 1 if total["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
