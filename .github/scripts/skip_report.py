"""Write which tests skipped on this runner, and why, to the job summary
(and the log). Reads the JUnit XML that pytest wrote."""

from __future__ import annotations

import os
import sys
import xml.etree.ElementTree as ET


def main(xml_path: str, runner: str) -> None:
    root = ET.parse(xml_path).getroot()
    total = skipped_n = 0
    rows = []
    for case in root.iter("testcase"):
        total += 1
        skip = case.find("skipped")
        if skip is not None:
            skipped_n += 1
            name = f'{case.get("classname", "")}::{case.get("name", "")}'
            rows.append((name, (skip.get("message") or "").replace("|", "\\|")))
    lines = [f"### Skipped tests on {runner}: {skipped_n} of {total}", ""]
    if rows:
        lines += ["| Test | Why |", "|---|---|"] + [f"| `{n}` | {m} |" for n, m in sorted(rows)]
    else:
        lines.append("None.")
    text = "\n".join(lines) + "\n"
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
