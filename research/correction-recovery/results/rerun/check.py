"""Check the public aggregates without access to private histories or model APIs."""

import csv
from pathlib import Path


def rows(name):
    with Path(__file__).with_name(name + ".csv").open(encoding="utf-8") as source:
        return list(csv.DictReader(source))


def total(group, field):
    return sum(int(r[field]) for r in group)


def check():
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    verification = {r["run"]: r for r in rows("verification")}
    assert len(verification) == 9
    for name, r in verification.items():
        assert int(r["verify_all_correct"]) == int(r["first_correct"]) + int(
            r["repairs"]
        ) - int(r["losses"])
        if name.endswith("+LEDGE"):
            arm = verification[name.split("+")[0]]
            for key in r.keys() - {"run"}:
                assert int(r[key]) == int(arm[key]) + int(verification["LEDGE"][key]), (
                    key
                )
    for key in verification["A"].keys() - {"run"}:
        assert verification["original"][key] == verification["A"][key]

    for r in rows("reversal"):
        if r["condition"] == "reversal":
            assert int(r["linked_misses"]) == int(r["below_top_four"]) + int(
                r["absent_from_results"]
            )
        assert int(r["linked_correct"]) == int(r["full_linked"]) + int(r["mini_linked"])
    for r in rows("trust"):
        assert max(int(r["switches"]), int(r["false_switches"])) <= int(r["eligible"])
        assert int(r["eligible"]) <= int(r["streams"])

    for name in ("agreement", "confidence"):
        data = rows(name)
        for run in ("original", "A", "B", "C", "LEDGE"):
            combined = [r for r in data if r["run"] == run and r["archive"] == "all"]
            assert len(combined) == 2
            for r in combined:
                parts = [
                    x
                    for x in data
                    if x["run"] == run
                    and x["reader"] == r["reader"]
                    and x["archive"] != "all"
                ]
                assert {x["archive"] for x in parts} == {"complete", "partial", "stale"}
                for field in r.keys() - {"run", "reader", "archive"}:
                    assert int(r[field]) == total(parts, field), (name, run, field)
            v = verification[run]
            if name == "agreement":
                # Errors of the rule "changed answer means the first was wrong".
                false_positive = int(v["first_correct"]) - (
                    total(combined, "same_answer")
                    - total(combined, "both_wrong_on_agreement")
                )
                assert false_positive + total(
                    combined, "both_wrong_on_agreement"
                ) == int(v["feedback_errors"])
            else:
                for field in ("decisions", "first_correct", "verify_all_correct"):
                    assert total(combined, field) == int(v[field])

    for r in rows("matched"):
        assert int(r["B_correct"]) - int(r["C_correct"]) == int(
            r["only_B_correct"]
        ) - int(r["only_C_correct"])
    budget = rows("budgets")
    for r in budget:
        assert int(r["checks"]) * 8 == int(r["decisions"]) * int(r["checks_per_eight"])
        predicted = int(r["initial_correct"]) + float(r["repairs"]) - float(r["losses"])
        assert abs(predicted - float(r["final_correct"])) < 0.000002
    for r in rows("contrasts"):

        def correct(label):
            if r["comparison"] in ("first", "verify_all"):
                return int(verification[label][r["comparison"] + "_correct"])
            runs = r["comparison"].split("+")
            group = [
                x
                for x in budget
                if x["run"] in runs
                and x["policy"] == label
                and x["checks_per_eight"] == r["checks_per_eight"]
            ]
            assert total(group, "decisions") == int(r["decisions"])
            return sum(float(x["final_correct"]) for x in group)

        assert (
            abs(correct(r["left"]) - correct(r["right"]) - float(r["difference"]))
            < 0.000004
        )
        assert float(r["lower_95"]) <= float(r["upper_95"])
    print(
        "All eight tables reconcile. Intervals require private family-level data to recompute."
    )


if __name__ == "__main__":
    check()
