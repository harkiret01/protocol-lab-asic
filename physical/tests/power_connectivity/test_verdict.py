#!/usr/bin/env python3
"""Exercise the verdict CLI with an archived VPWR excerpt and synthetic controls."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


FIXTURES = Path(__file__).resolve().parent
SCRIPT = FIXTURES.parents[1] / "power_connectivity_verdict.py"


def check_case(work, name, vpwr, vgnd, expected, problem=None):
    vpwr_path = work / f"{name}.log"
    vpwr_path.write_text(vpwr, encoding="utf-8")
    output = work / "power-connectivity.json"
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(vpwr_path), str(FIXTURES / vgnd), "--output", str(output)],
        check=False,
        text=True,
        capture_output=True,
    )
    data = json.loads(output.read_text())
    verdicts = tuple(data["nets"][net]["verdict"] for net in ("VPWR", "VGND"))
    overall = "PASS" if expected == ("PASS", "PASS") else "FAIL"
    assert (verdicts, data["verdict"], result.returncode) == (expected, overall, int(overall == "FAIL")), result
    print(f"{name} | VPWR {verdicts[0]} | VGND {verdicts[1]} | overall {overall} | exit {result.returncode}")
    if problem:
        assert any(problem in net["problems"] for net in data["nets"].values()), data
        print(f"  {problem}")


def main():
    archived = (FIXTURES / "vpwr-reviewed.log").read_text()
    assert archived.count("PSM-0043") == 34
    marker_count = "PSM marker count for VPWR: "
    checked = "vgnd-checked.log"
    good = archived + marker_count + "34\n"
    with TemporaryDirectory() as directory:
        work = Path(directory)
        check_case(work, "reviewed-34-shorts", good, checked, ("PASS", "PASS"))
        clean = "[INFO PSM-0040] All shapes on net VPWR are connected.\n"
        check_case(work, "clean-grid", clean, checked, ("PASS", "PASS"))
        for case, problem in (
            ("added-unconnected-shape", "unconnected shapes or instances"),
            ("added-unconnected-instance", "unconnected shapes or instances"),
            ("added-other-instance", "short outside the reviewed SRAM obstruction"),
            ("added-outside-band", "short outside the reviewed SRAM obstruction"),
        ):
            extra = (FIXTURES / f"{case}.log").read_text()
            check_case(work, case, extra + archived + marker_count + "35\n", checked, ("FAIL", "PASS"), problem)
        check_case(work, "empty-vpwr", (FIXTURES / "empty.log").read_text(), checked,
                   ("FAIL", "PASS"), "no check completion evidence for this net")
        check_case(work, "empty-vgnd", good, "empty.log",
                   ("PASS", "FAIL"), "no check completion evidence for this net")
        check_case(work, "missing-marker-count", archived, checked,
                   ("FAIL", "PASS"), "no check completion evidence for this net")
        check_case(work, "marker-count-mismatch", archived + marker_count + "35\n", checked,
                   ("FAIL", "PASS"), "marker count disagrees with the log")
        check_case(work, "wrong-layer", good.replace("Metal4", "Metal3", 1), checked,
                   ("FAIL", "PASS"), "short outside the reviewed SRAM obstruction")
        failure = "[ERROR PSM-0069] Check connectivity failed on VPWR.\n"
        check_case(work, "failure-without-markers", failure + marker_count + "0\n", checked,
                   ("FAIL", "PASS"), "failed check without a consistent short report")
        truncated = "[WARNING PSM-0044] Stopped checking VPWR after 34 shorted shapes, the design holds more than this reports.\n"
        check_case(work, "truncated-short-check", truncated + good, checked,
                   ("FAIL", "PASS"), "unconnected nodes or incomplete short checking")


if __name__ == "__main__":
    main()
