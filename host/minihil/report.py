"""HTML and JUnit XML reports of a test run."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from html import escape
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from .config.testcase import EXPECT
from .protocol import DeviceInfo
from .runner import CaseResult, Outcome, StepResult

_VERDICTS = (Outcome.PASS, Outcome.FAIL, Outcome.ERROR)
_NOT_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


@dataclass(frozen=True)
class RunInfo:
    path: Path  # test file or folder
    port: str
    started: datetime
    device: DeviceInfo | None  # None: no test reached the device
    retries: int = 0  # requests resent on the host link
    notice: str = ""  # shown prominently, for example that no real board was used


def write_reports(directory: Path, run: RunInfo, results: Sequence[CaseResult]) -> Path:
    """Write report.html and junit.xml into a new folder in directory, and return the folder."""
    folder = _new_folder(directory, f"{run.started:%Y-%m-%d_%H%M%S}_{run.path.resolve().stem}")
    (folder / "report.html").write_text(html_report(run, results), encoding="utf-8", newline="\n")
    (folder / "junit.xml").write_bytes(junit_report(run, results))
    return folder


def _new_folder(directory: Path, name: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)  # fails here, not forever below, if directory is a file
    number = 1
    while True:
        folder = directory / (name if number == 1 else f"{name}_{number}")
        try:
            folder.mkdir()
            return folder
        except FileExistsError:
            number += 1


def _traceability(run: RunInfo, results: Sequence[CaseResult]) -> list[tuple[str, str]]:
    rows = [("Date", run.started.isoformat(sep=" ", timespec="seconds")), ("Tests", str(run.path)),
            ("Host software", f"minihil {_host_version()}"), ("Port", run.port)]
    if run.device:
        info = run.device
        rows += [("Board", f"{info.board_name or 'unknown'} (0x{info.board_id:04X}), UID {info.uid.hex()}"),
                 ("Firmware", ".".join(map(str, info.firmware_version))), ("Protocol", f"v{info.protocol_version}")]
    else:
        rows.append(("Board", "no answer"))
    rows.append(("Link retries", str(run.retries)))
    if run.notice:
        rows.insert(0, ("Notice", run.notice))
    files = dict.fromkeys(file for role in ("hardware", "profile", "test case") for result in results
                          for file in result.case.files if file.role == role)
    rows += [(f"SHA-256 {file.role} {file.path.name}", file.sha256) for file in files]
    return rows


def _host_version() -> str:
    try:
        return version("minihil")
    except PackageNotFoundError:
        return "(not installed)"


# ---- JUnit ----

def junit_report(run: RunInfo, results: Sequence[CaseResult]) -> bytes:
    counts = Counter(result.outcome for result in results)
    totals = {"tests": str(len(results)), "failures": str(counts[Outcome.FAIL]), "errors": str(counts[Outcome.ERROR]),
              "time": f"{sum(result.duration_s for result in results):.3f}"}
    root = ET.Element("testsuites", totals)
    suite = ET.SubElement(root, "testsuite", {"name": run.path.resolve().stem, **totals, "skipped": "0",
                                              "timestamp": run.started.isoformat(timespec="seconds")})
    properties = ET.SubElement(suite, "properties")
    for name, value in _traceability(run, results):
        ET.SubElement(properties, "property", name=name, value=_xml(value))
    for result in results:
        case = ET.SubElement(suite, "testcase", name=result.case.id, time=f"{result.duration_s:.3f}",
                             classname=result.case.plan.profile.profile.id)
        if result.outcome is not Outcome.PASS:
            problems = result.problems
            kind = "failure" if result.outcome is Outcome.FAIL else "error"
            ET.SubElement(case, kind, message=_xml(problems[0])).text = _xml("\n".join(problems))
        ET.SubElement(case, "system-out").text = _xml("\n".join(map(_log_line, result.steps)))
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _log_line(step: StepResult) -> str:
    readings = "; ".join(f"{r.target.name} = {r.text}" + (f" (expected {r.criterion.expected})" if r.criterion else "")
                         for r in step.readings)
    parts = [f"{step.start_s:8.3f} s  {step.phase}[{step.number}]  {step.outcome:<7}  {step.step.text}",
             readings, step.message]
    return "  |  ".join(part for part in parts if part)


def _xml(text: str) -> str:
    """Characters XML does not allow, for example from a damaged message, would make the file unreadable."""
    return _NOT_XML.sub("?", text)


# ---- HTML ----

_CSS = """
:root { color-scheme: light dark; --bg:#fff; --fg:#1c2024; --dim:#5b6570; --line:#dde1e6; --soft:#f5f6f8;
        --pass:#1a7f37; --fail:#c62828; --error:#a15c00; }
@media (prefers-color-scheme: dark) { :root { --bg:#15181c; --fg:#e4e7eb; --dim:#9aa4af; --line:#30363d; --soft:#1d2126;
        --pass:#4cc26a; --fail:#ff7b72; --error:#e3a341; } }
body { margin:0 auto; padding:24px; max-width:1100px; background:var(--bg); color:var(--fg);
       font:14px/1.5 "Segoe UI", system-ui, sans-serif; }
h1 { font-size:22px; margin:0 0 4px; } h2 { font-size:16px; margin:28px 0 8px; }
.dim { color:var(--dim); } .PASS { color:var(--pass); } .FAIL { color:var(--fail); } .ERROR { color:var(--error); }
.verdict { font-weight:600; white-space:nowrap; }
.scroll { overflow-x:auto; }
table { border-collapse:collapse; width:100%; } th, td { padding:5px 10px; text-align:left; vertical-align:top;
        border-bottom:1px solid var(--line); } th { color:var(--dim); font-weight:600; }
td.num, th.num { text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }
code { font-family:Consolas, monospace; font-size:13px; overflow-wrap:anywhere; }
details { border:1px solid var(--line); border-radius:6px; margin:10px 0; }
summary { padding:10px 12px; cursor:pointer; background:var(--soft); border-radius:6px; }
details > :not(summary) { margin:10px 12px; }
""".strip()


def html_report(run: RunInfo, results: Sequence[CaseResult]) -> str:
    counts = Counter(result.outcome for result in results)
    overall = next((o for o in (Outcome.ERROR, Outcome.FAIL) if counts[o]), Outcome.PASS)
    summary = ", ".join(f"{counts[o]} {_verdict(o)}" for o in _VERDICTS)
    trace = "".join(f"<tr><th>{escape(name)}</th><td><code>{escape(value)}</code></td></tr>"
                    for name, value in _traceability(run, results))
    title = f"{overall}: {run.path.resolve().stem}"
    notice = f'<p class="ERROR"><b>{escape(run.notice)}</b></p>\n' if run.notice else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<style>
{_CSS}
</style></head>
<body>
<h1>{_verdict(overall)} {escape(run.path.resolve().stem)}</h1>
<p class="dim">{len(results)} tests: {summary}. {run.started:%Y-%m-%d %H:%M:%S}</p>
{notice}<h2>Tests</h2>
{"".join(map(_html_case, results))}
<h2>Traceability</h2>
<div class="scroll"><table>{trace}</table></div>
</body>
</html>
"""


def _html_case(result: CaseResult) -> str:
    case = result.case
    errors = "".join(f'<p class="ERROR">{escape(error)}</p>' for error in result.errors)
    rows = "".join(map(_html_step, result.steps))
    return f"""<details{' open' if result.outcome is not Outcome.PASS else ''}>
<summary>{_verdict(result.outcome)} <b>{escape(case.name)}</b>
<span class="dim">{escape(case.id)}, profile {escape(case.plan.profile.profile.id)}, {result.duration_s:.2f} s</span></summary>
{errors}<div class="scroll"><table>
<tr><th>Step</th><th class="num">Time (s)</th><th>Action</th><th>Signal</th><th>Expected</th><th>Measured</th><th>Result</th></tr>
{rows}</table></div>
</details>
"""


def _html_step(result: StepResult) -> str:
    span = max(len(result.readings), 1)
    name = f"<b>{escape(result.step.name)}</b><br>" if result.step.name else ""
    message = f'<br><span class="ERROR">{escape(result.message)}</span>' if result.message else ""
    head = (f'<td rowspan="{span}"><code>{result.phase}[{result.number}]</code></td>'
            f'<td class="num" rowspan="{span}">{"" if result.outcome is Outcome.NOT_RUN else f"{result.start_s:.3f}"}</td>'
            f'<td rowspan="{span}">{name}{escape(result.step.text)}{message}</td>')
    if not result.readings:
        return f"<tr>{head}<td></td><td></td><td></td><td>{_verdict(result.outcome)}</td></tr>\n"
    cells = []
    for reading in result.readings:
        outcome = result.outcome
        if result.step.kind == EXPECT:
            outcome = Outcome.PASS if reading.ok else Outcome.FAIL
        cells.append(f"<td><code>{escape(reading.target.name)}</code></td>"
                     f"<td>{escape(reading.criterion.expected) if reading.criterion else ''}</td>"
                     f"<td>{escape(reading.text)}</td><td>{_verdict(outcome)}</td>")
    return "".join(f"<tr>{head if index == 0 else ''}{cell}</tr>\n" for index, cell in enumerate(cells))


def _verdict(outcome: Outcome) -> str:
    return f'<span class="verdict {outcome if outcome in _VERDICTS else "dim"}">{outcome}</span>'
