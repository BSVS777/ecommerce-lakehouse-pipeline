"""Weighted DBMS selection matrix.

The matrix is data: `docs/benchmarks/matrix.yml` (criteria, weights per role, scores 1-5 and a one-line
justification per cell). Justifications cite measurements with placeholders such as
`{m:bulk_insert_orders.postgresql.median}`, resolved from `docs/benchmarks/results.json` when the tables are
rendered into `docs/dbms-selection.md`, so a figure in the document can only come from the committed results.

    python -m bench.matrix            # print the rendered tables
    python -m bench.matrix --write    # update the generated block of docs/dbms-selection.md
    python -m bench.matrix --check    # exit 1 when the document is not up to date or the matrix is invalid
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

from bench import report

DOCS = Path(__file__).resolve().parents[1] / "docs"
MATRIX_PATH = DOCS / "benchmarks" / "matrix.yml"
RESULTS_PATH = DOCS / "benchmarks" / "results.json"
DOC_PATH = DOCS / "dbms-selection.md"
START, END = "<!-- matrix:start -->", "<!-- matrix:end -->"
PERFORMANCE = "performance"  # the criterion that holds the measurements
PLACEHOLDER = re.compile(r"\{m:([a-z0-9_]+)\.([a-z0-9_]+)\.([a-z_0-9]+)\}")


def load(path: Path = MATRIX_PATH) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def load_results(path: Path = RESULTS_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def resolve(text: str, results: dict) -> str:
    """Replace every `{m:workload.engine.field}` with the figure from the results (KeyError if missing)."""
    return PLACEHOLDER.sub(lambda m: report.fmt_number(report.lookup(results, *m.groups())), text)


def totals(role: dict) -> dict[str, float]:
    """Weighted total per option on the 1-5 scale: sum(weight% x score)."""
    return {option["id"]: sum(role["weights"][c] / 100 * score[0] for c, score in option["scores"].items())
            for option in role["options"]}


def winner(role: dict) -> str:
    ranked = sorted(totals(role).items(), key=lambda item: item[1], reverse=True)
    if len(ranked) > 1 and abs(ranked[0][1] - ranked[1][1]) < 1e-9:
        raise ValueError(f"tie in role {role['id']}: {ranked[0][0]} and {ranked[1][0]}")
    return ranked[0][0]


BANDS = ((1.0, 5), (1.5, 4), (3.0, 3), (10.0, 2))  # ratio to the best measured engine -> score; slower -> 1


def ratio_score(ratio: float) -> int:
    """Score of an engine that is `ratio` times worse than the best measured one (1.0 = the best)."""
    for limit, score in BANDS:
        if ratio <= limit + 1e-9:
            return score
    return 1


def performance_scores(role: dict, results: dict) -> dict[str, int]:
    """Performance score of every measured option, computed from the results (never typed by hand): for each
    workload of `performance_workloads` the best median scores 5, up to 1.5x worse 4, up to 3x 3, up to 10x 2,
    worse 1; the score is the mean over the workloads, rounded half up."""
    measured = [o for o in role["options"] if o.get("measured")]
    per_option: dict[str, list[int]] = {o["id"]: [] for o in measured}
    for workload in role.get("performance_workloads", []):
        found = {}
        for option in measured:
            try:
                found[option["id"]] = report.find(results, workload, option.get("engine", option["id"]))
            except KeyError:
                continue
        if not found:
            continue
        higher = next(iter(found.values()))["better"] == "higher"
        medians = {oid: rec["median"] for oid, rec in found.items()}
        best = max(medians.values()) if higher else min(medians.values())
        for oid, median in medians.items():
            per_option[oid].append(ratio_score(best / median if higher else median / best))
    missing = [oid for oid, scores in per_option.items() if not scores]
    if missing:
        raise KeyError(f"no results for {missing} in the performance workloads of role {role.get('id')}")
    return {oid: int(sum(scores) / len(scores) + 0.5) for oid, scores in per_option.items()}


def sensitivity(role: dict) -> dict[str, str]:
    """Winner of the role when the weight of one criterion is doubled (weights renormalized to 100)."""
    outcome = {}
    for criterion in role["weights"]:
        weights = dict(role["weights"])
        weights[criterion] *= 2
        scale = 100 / sum(weights.values())
        try:
            outcome[criterion] = winner({**role, "weights": {c: w * scale for c, w in weights.items()}})
        except ValueError:
            outcome[criterion] = "tie"
    return outcome


def validate(matrix: dict, results: dict) -> list[str]:
    errors: list[str] = []
    criteria = [c["id"] for c in matrix.get("criteria", [])]
    if len(set(criteria)) != len(criteria) or not criteria:
        errors.append("criteria must be non-empty with unique ids")
    if PERFORMANCE not in criteria:
        errors.append(f"criteria must include {PERFORMANCE!r}")
    for index, text in enumerate(matrix.get("highlights", [])):
        try:
            resolve(text, results)
        except KeyError as error:
            errors.append(f"highlights[{index}]: placeholder does not resolve ({error.args[0]})")
    role_ids = set()
    for role in matrix.get("roles", []):
        where = f"role {role.get('id')}"
        if role.get("id") in role_ids:
            errors.append(f"{where}: duplicate role id")
        role_ids.add(role.get("id"))
        weights = role.get("weights", {})
        if set(weights) != set(criteria):
            errors.append(f"{where}: weights must cover exactly the criteria {criteria}")
        elif any(not isinstance(w, (int, float)) or w < 0 for w in weights.values()):
            errors.append(f"{where}: weights must be numbers >= 0")
        elif abs(sum(weights.values()) - 100) > 1e-9:
            errors.append(f"{where}: weights sum to {sum(weights.values())}, not 100")
        option_ids = [o["id"] for o in role.get("options", [])]
        if len(set(option_ids)) != len(option_ids) or len(option_ids) < 2:
            errors.append(f"{where}: needs at least two options with unique ids")
        scores_ok = True
        for option in role.get("options", []):
            here = f"{where}, option {option['id']}"
            if not isinstance(option.get("measured"), bool):
                errors.append(f"{here}: measured must be true or false")
            scores = option.get("scores", {})
            for criterion in criteria:
                if criterion not in scores:
                    errors.append(f"{here}: missing score for {criterion}")
                    scores_ok = False
                    continue
                score, why = (list(scores[criterion]) + [None, None])[:2]
                if not isinstance(score, int) or isinstance(score, bool) or not 1 <= score <= 5:
                    errors.append(f"{here}, {criterion}: score must be an integer 1-5")
                    scores_ok = False
                if not isinstance(why, str) or not why.strip():
                    errors.append(f"{here}, {criterion}: a one-line justification is required")
                    scores_ok = False
                    continue
                try:
                    resolve(why, results)
                except KeyError as error:
                    errors.append(f"{here}, {criterion}: placeholder does not resolve ({error.args[0]})")
            errors += _measurement_rules(here, option, criteria)
        if any(o.get("measured") for o in role.get("options", [])):
            try:
                expected = performance_scores(role, results)
            except KeyError as error:
                errors.append(f"{where}: cannot compute the performance scores ({error.args[0]})")
            else:
                for option in role["options"]:
                    given = option.get("scores", {}).get(PERFORMANCE, [None])[0]
                    if option.get("measured") and given != expected[option["id"]]:
                        errors.append(f"{where}, option {option['id']}: the performance score is {given} but the rule "
                                      f"over the measurements gives {expected[option['id']]}")
        if scores_ok and weights and set(weights) == set(criteria) and len(set(option_ids)) == len(option_ids):
            try:
                if role.get("chosen") != winner(role):
                    errors.append(f"{where}: chosen is {role.get('chosen')!r} but the weighted winner is {winner(role)!r}")
            except ValueError as error:
                errors.append(f"{where}: {error}")
    return errors


def _measurement_rules(here: str, option: dict, criteria: list[str]) -> list[str]:
    errors = []
    scores = option.get("scores", {})
    perf = scores.get(PERFORMANCE)
    if perf and isinstance(perf[1], str):
        if option.get("measured") is True and "{m:" not in perf[1]:
            errors.append(f"{here}: a measured option must cite its measurements in {PERFORMANCE}")
        if option.get("measured") is False and not perf[1].startswith("Not measured"):
            errors.append(f"{here}: an unmeasured option's {PERFORMANCE} justification must start with 'Not measured'")
    if option.get("measured") is False:
        for criterion, cell in scores.items():
            if isinstance(cell[1], str) and "{m:" in cell[1]:
                errors.append(f"{here}, {criterion}: an unmeasured option must not cite measurements")
    return errors


# --- rendering ---

def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def render_role(role: dict, criteria: list[dict], results: dict) -> str:
    totals_by_option = totals(role)
    best = winner(role)
    options = role["options"]
    label = {o["id"]: o["name"] + ("" if o["measured"] else " (not measured)") for o in options}
    lines = [f"### {role['title']}", "", role.get("summary", "").strip(), ""] if role.get("summary") else [f"### {role['title']}", ""]
    chosen = next(o for o in options if o["id"] == best)
    lines += [f"**Selected: {chosen['name']}** with a weighted total of {totals_by_option[best]:.2f} out of 5.", ""]
    lines += ["| Criterion | Weight | " + " | ".join(label[o["id"]] for o in options) + " |",
              "|---|---:|" + "---:|" * len(options)]
    for criterion in criteria:
        cid = criterion["id"]
        lines.append(f"| {criterion['name']} | {role['weights'][cid]:g}% | "
                     + " | ".join(str(o["scores"][cid][0]) for o in options) + " |")
    lines.append("| **Weighted total (1-5)** | 100% | " + " | ".join(
        f"**{totals_by_option[o['id']]:.2f}**" if o["id"] == best else f"{totals_by_option[o['id']]:.2f}"
        for o in options) + " |")
    changes = {c: w for c, w in sensitivity(role).items() if w != best}
    names_by_criterion = {c["id"]: c["name"] for c in criteria}
    if changes:
        lines += ["", "Sensitivity: doubling the weight of one criterion (renormalized to 100%) changes the winner when it is "
                  + "; ".join(f"{names_by_criterion[c]} ({'tie' if w == 'tie' else label[w]})" for c, w in changes.items()) + "."]
    else:
        lines += ["", "Sensitivity: doubling the weight of any single criterion (renormalized to 100%) does not change the winner."]
    lines += ["", "Justification of every score:", "", "| Criterion | Option | Score | Why |", "|---|---|---:|---|"]
    for criterion in criteria:
        for option in options:
            score, why = option["scores"][criterion["id"]][:2]
            lines.append(f"| {criterion['name']} | {label[option['id']]} | {score} | {_cell(resolve(why, results))} |")
    return "\n".join(lines)


def render_all(matrix: dict, results: dict) -> str:
    parts = []
    if matrix.get("highlights"):
        parts.append("### Key measurements\n\n" + "\n".join(f"- {resolve(h, results)}" for h in matrix["highlights"]))
    rows = ["### Selected engine per role", "", "| Role | Selected | Weighted total | Runner-up | Total |", "|---|---|---:|---|---:|"]
    for role in matrix["roles"]:
        ranked = sorted(totals(role).items(), key=lambda item: item[1], reverse=True)
        names_by_id = {o["id"]: o["name"] + ("" if o["measured"] else " (not measured)") for o in role["options"]}
        rows.append(f"| {role['title']} | **{names_by_id[winner(role)]}** | {ranked[0][1]:.2f} | "
                    f"{names_by_id[ranked[1][0]]} | {ranked[1][1]:.2f} |")
    parts.append("\n".join(rows))
    parts += [render_role(role, matrix["criteria"], results) for role in matrix["roles"]]
    return "\n\n".join(parts)


def sync_doc(text: str, rendered: str) -> str:
    """Replace the content between the generated-block markers of the document."""
    start, end = text.find(START), text.find(END)
    if start < 0 or end < start:
        raise ValueError(f"the document needs the markers {START} and {END}")
    return text[:start + len(START)] + "\n" + rendered.strip("\n") + "\n" + text[end:]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="update the generated block of docs/dbms-selection.md")
    parser.add_argument("--check", action="store_true", help="exit 1 if the matrix is invalid or the document is stale")
    args = parser.parse_args(argv)

    matrix, results = load(), load_results()
    errors = validate(matrix, results)
    if errors:
        print("\n".join(f"error: {e}" for e in errors), file=sys.stderr)
        return 1
    rendered = render_all(matrix, results)
    if not (args.write or args.check):
        print(rendered)
        return 0
    current = DOC_PATH.read_text(encoding="utf-8")
    updated = sync_doc(current, rendered)
    if args.check:
        print("docs/dbms-selection.md is up to date" if updated == current else "docs/dbms-selection.md is stale")
        return 0 if updated == current else 1
    DOC_PATH.write_text(updated, encoding="utf-8", newline="\n")
    print(f"updated {DOC_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
