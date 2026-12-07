"""Live quality check of the board AI against the local model.

Not part of pytest: it asks the real model (Ollama from backend/.env) and takes minutes.
Each task runs in the board's own request (generate_board_response) and the answer is graded by
the values that must appear in it. Run from backend/:

    ../.venv-mac/bin/python -m evals.ai_quality                 # both modes, all tasks
    ../.venv-mac/bin/python -m evals.ai_quality --modes current  # only the current behaviour
    ../.venv-mac/bin/python -m evals.ai_quality --only ineq      # tasks whose id starts with ineq

"current": a solution is written without tools as soon as the model answers in text.
"reminded": as before the speed-up, the model is reminded twice to call a tool first.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass, field

from app import ai


@dataclass
class Case:
    id: str
    mode: str  # solution | check | hint
    problem: str
    # Every group must match: a group is a list of alternatives, any one of them is enough.
    expect: list[list[str]] = field(default_factory=list)
    # For a check: True = the work is right (no warning, >= 95%), False = it has an error.
    correct: bool | None = None


CASES: list[Case] = [
    # --- exponential inequalities (the board's lesson) ---
    Case("ineq-exp-1", "solution", "Решите неравенство: 5^(x-1) < 25", [["x<3", "(-∞,3)", "(-\\infty,3)"]]),
    Case("ineq-exp-2", "solution", r"Решите неравенство: 3^{2-x} \geq 9", [["x≤0", "(-∞,0]", "(-\\infty,0]"]]),
    Case("ineq-exp-3", "solution", r"Решите неравенство: \left(\frac{1}{3}\right)^{5-3x} \leq 81", [["x≤3", "(-∞,3]", "(-\\infty,3]"]]),
    Case("ineq-exp-4", "solution", r"Решите неравенство: 6^{2x} \leq \frac{1}{36}", [["x≤-1", "(-∞,-1]", "(-\\infty,-1]"]]),
    Case("ineq-exp-5", "solution", "Решите неравенство: 2^(x+1) > 16", [["x>3", "(3,+∞)", "(3,∞)", "(3,+\\infty)", "(3,\\infty)"]]),
    Case("ineq-exp-6", "solution", r"Решите неравенство: \left(\frac{1}{2}\right)^{x} > 8", [["x<-3", "(-∞,-3)", "(-\\infty,-3)"]]),
    Case("ineq-exp-7", "solution", "Решите неравенство: 4^x >= 2", [["x≥1/2", "x≥0.5", "x≥0,5", "[1/2,", "[0.5,", "\\frac{1}{2}"]]),
    # --- other inequalities ---
    Case("ineq-quad-1", "solution", "Решите неравенство: x^2 - 5x + 6 > 0", [["x<2", "(-∞,2)", "(-\\infty,2)"], ["x>3", "(3,"]]),
    Case("ineq-quad-2", "solution", "Решите неравенство: x^2 - 4 <= 0", [["-2≤x≤2", "[-2,2]"]]),
    Case("ineq-lin-1", "solution", "Решите неравенство: 3x - 7 > 2", [["x>3", "(3,"]]),
    Case("ineq-abs-1", "solution", "Решите неравенство: |x - 3| < 2", [["1<x<5", "(1,5)"]]),
    # --- equations ---
    Case("eq-lin-1", "solution", "Решите уравнение: 2x + 5 = 11", [["x=3"]]),
    Case("eq-lin-2", "solution", "Решите уравнение: 3x - 7 = 2x + 1", [["x=8"]]),
    Case("eq-quad-1", "solution", "Решите уравнение: x^2 - 5x + 6 = 0", [["2"], ["3"]]),
    Case("eq-quad-2", "solution", "Решите уравнение: x^2 + 2x - 15 = 0", [["3"], ["-5"]]),
    Case("eq-quad-3", "solution", "Решите уравнение: x^2 + 4 = 0", [["нет", "∅", "\\varnothing", "\\emptyset"]]),
    Case("eq-exp-1", "solution", "Решите уравнение: 4^x = 64", [["x=3"]]),
    Case("eq-exp-2", "solution", "Решите уравнение: 2^x \\cdot 2^3 = 32", [["x=2"]]),
    Case("eq-log-1", "solution", "Решите уравнение: log_2(x) = 3", [["x=8"]]),
    Case("eq-root-1", "solution", "Решите уравнение: \\sqrt{x + 1} = 3", [["x=8"]]),
    Case("eq-sys-1", "solution", "Решите систему: 2x + y = 7, x - y = 2", [["x=3"], ["y=1"]]),
    # --- calculus, algebra, trigonometry ---
    Case("calc-der-1", "solution", "Найдите производную f(x) = x^3 \\sin x", [["3x^2\\sin", "3x^{2}\\sin", "3x²sin", "3x^2sin"], ["x^3\\cos", "x^{3}\\cos", "x³cos", "x^3cos"]]),
    Case("calc-int-1", "solution", "Вычислите интеграл \\int_0^1 x^2 dx", [["1/3", "\\frac{1}{3}", "0.333", "0,333"]]),
    Case("alg-simp-1", "solution", "Упростите выражение: \\sin^2 x + \\cos^2 x", [["=1", "равно1", "1."]]),
    Case("alg-fact-1", "solution", "Разложите на множители: x^2 - 9", [["(x-3)(x+3)", "(x+3)(x-3)"]]),
    Case("trig-1", "solution", "Вычислите: \\sin 30° + \\cos 60°", [["=1", "равно1", "1."]]),
    Case("trig-identity-1", "solution", "Докажите тождество: \\sin \\alpha + \\sin \\beta = 2 \\sin\\frac{\\alpha+\\beta}{2} \\cos\\frac{\\alpha-\\beta}{2}", [["\\cos", "cos"]]),
    Case("log-1", "solution", "Вычислите: \\lg 100 + \\lg 1000", [["=5", "5."]]),
    Case("seq-1", "solution", "Арифметическая прогрессия: a_1 = 2, d = 3. Найдите a_{10}", [["29"]]),
    Case("pct-1", "solution", "Найдите 15% от 200", [["30"]]),
    Case("word-1", "solution", "Поезд шёл 2,5 часа со скоростью 60 км/ч. Какое расстояние он прошёл?", [["150"]]),
    Case("word-2", "solution", "В классе 30 учеников, 40% из них девочки. Сколько в классе мальчиков?", [["18"]]),
    # --- checks: right and wrong work ---
    Case("check-ineq-right", "check", "Решите неравенство 6^(2x) <= 1/36\n6^(2x) <= 6^(-2)\n2x <= -2\nx <= -1", correct=True),
    Case("check-ineq-wrong", "check", "Решите неравенство 6^(2x) <= 1/36\n6^(2x) <= 6^(-2)\n2x <= -2\nx <= 1", correct=False),
    Case("check-ineq-sign", "check", "Решите неравенство (1/2)^x > 8\n(1/2)^x > (1/2)^(-3)\nx > -3", correct=False),
    Case("check-eq-right", "check", "Решите уравнение x^2 - 5x + 6 = 0\nD = 25 - 24 = 1\nx1 = 2, x2 = 3", correct=True),
    Case("check-eq-wrong", "check", "Решите уравнение x^2 - 5x + 6 = 0\nD = 25 - 24 = 1\nx1 = 1, x2 = 6", correct=False),
    Case("check-lin-right", "check", "Решите уравнение 2x + 5 = 11\n2x = 6\nx = 3", correct=True),
    Case("check-lin-wrong", "check", "Решите уравнение 2x + 5 = 11\n2x = 16\nx = 8", correct=False),
]


def _normalize(text: str) -> str:
    value = text.lower()
    for old, new in (
        ("\\left", ""), ("\\right", ""), ("\\(", ""), ("\\)", ""), ("\\[", ""), ("\\]", ""), ("$", ""),
        ("\\leqslant", "≤"), ("\\geqslant", "≥"), ("\\leq", "≤"), ("\\geq", "≥"), ("\\le", "≤"), ("\\ge", "≥"),
        ("<=", "≤"), (">=", "≥"), ("⩽", "≤"), ("⩾", "≥"), ("−", "-"), ("–", "-"), ("\\cdot", ""),
        ("\\infty", "∞"), ("+∞", "∞"), ("\\,", ""), ("\\;", ""), ("·", ""), ("{", ""), ("}", ""),
    ):
        value = value.replace(old, new)
    value = re.sub(r"\\frac(\d+)(\d+)", r"\1/\2", value)
    return re.sub(r"\s+", "", value)


def _grade(case: Case, text: str, steps: list[dict]) -> tuple[bool, str]:
    if case.mode == "check":
        warning = any(step.get("kind") == "warning" for step in steps)
        match = re.search(r"(\d{1,3})\s*%", text)
        percent = int(match.group(1)) if match else None
        said_right = not warning and (percent is None or percent >= 95) and "не удалось" not in text.lower()
        unsure = "не удалось" in text.lower()
        if unsure:
            return False, "не смог определить"
        return said_right == case.correct, ("сказал «верно»" if said_right else "нашёл ошибку")
    body = _normalize(text)
    for group in case.expect:
        if not any(_normalize(option) in body for option in group):
            return False, f"нет {group[0]!r}"
    return True, ""


class _Reminders:
    """Overrides how often a solution is reminded to call a tool, for the 'reminded' mode."""

    def __init__(self, reminders: int | None) -> None:
        self.reminders = reminders
        self.original = ai._local_chat_with_tools

    def __enter__(self):
        if self.reminders is not None:
            original = self.original
            reminders = self.reminders

            def patched(*args, **kwargs):
                if kwargs.get("tool_reminders") == 0:
                    kwargs["tool_reminders"] = reminders
                return original(*args, **kwargs)

            ai._local_chat_with_tools = patched
        return self

    def __exit__(self, *_exc):
        ai._local_chat_with_tools = self.original


def run(cases: list[Case], mode_name: str, reminders: int | None) -> list[dict]:
    rows = []
    with _Reminders(reminders):
        for case in cases:
            started = time.time()
            try:
                result = ai.generate_board_response(case.mode, case.problem, subject="algebra", include_actions=True)
                text, steps = result[0], result[1]
                ok, why = _grade(case, text, steps)
            except Exception as exc:  # noqa: BLE001
                text, ok, why = "", False, f"ошибка: {exc}"[:120]
            seconds = time.time() - started
            rows.append({"mode": mode_name, "id": case.id, "ok": ok, "why": why, "seconds": round(seconds, 1),
                         "answer": text.replace("\n", " / ")[:400]})
            print(f"{mode_name:9} {'OK ' if ok else 'BAD'} {seconds:6.1f}s  {case.id:18} {why}", flush=True)
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--modes", default="current,reminded")
    parser.add_argument("--only", default="")
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    cases = [case for case in CASES if case.id.startswith(args.only)]
    modes = {"current": None, "reminded": 2}
    rows = []
    for name in args.modes.split(","):
        rows += run(cases, name, modes[name])
    print()
    for name in args.modes.split(","):
        mine = [row for row in rows if row["mode"] == name]
        right = sum(row["ok"] for row in mine)
        total_time = sum(row["seconds"] for row in mine)
        print(f"{name:9} верно {right}/{len(mine)}, всего {total_time / 60:.1f} мин, в среднем {total_time / max(1, len(mine)):.1f} с")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(rows, handle, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
