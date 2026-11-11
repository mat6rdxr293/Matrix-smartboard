import json
from types import SimpleNamespace

import app.ai as ai_module


def test_local_ai_executes_tool_call_and_returns_final_answer(monkeypatch):
    requests = []
    tool_call = SimpleNamespace(
        id="call-1",
        function=SimpleNamespace(
            name="math_solve",
            arguments='{"equation":"x^2 - 4 = 0","variable":"x"}',
        ),
    )
    responses = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=None, tool_calls=[tool_call])
                )
            ]
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="Корни: $$x=-2$$ и $$x=2$$",
                        tool_calls=[],
                    )
                )
            ]
        ),
    ]

    class FakeCompletions:
        def create(self, **kwargs):
            requests.append(kwargs)
            return responses[len(requests) - 1]

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setattr(ai_module, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(ai_module, "get_openai_key", lambda: None)
    monkeypatch.setattr(ai_module.settings, "ai_base_url", "http://localhost:11434/v1")
    monkeypatch.setattr(ai_module.settings, "ai_model", "qwen")
    monkeypatch.setattr(ai_module.settings, "ai_tools_enabled", True)

    result = ai_module.generate_ai_response(
        "solution",
        "Реши x^2 - 4 = 0",
        subject="algebra",
    )

    assert result == "Корни: $$x=-2$$ и $$x=2$$"
    assert len(requests) == 2
    assert requests[0]["tools"]
    assert requests[0]["tool_choice"] == "required"
    assert "tool_choice" not in requests[1]
    assert requests[0]["messages"][0]["role"] == "system"
    assert requests[1]["messages"][-1]["role"] == "tool"
    assert '"solutions"' in requests[1]["messages"][-1]["content"]


def test_humanities_local_ai_does_not_send_stem_tools(monkeypatch):
    captured = {}

    class FakeCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="Ответ", tool_calls=[])
                    )
                ]
            )

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setattr(ai_module, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(ai_module, "get_openai_key", lambda: None)
    monkeypatch.setattr(ai_module.settings, "ai_base_url", "http://localhost:11434/v1")
    monkeypatch.setattr(ai_module.settings, "ai_model", "qwen")
    monkeypatch.setattr(ai_module.settings, "ai_tools_enabled", True)

    result = ai_module.generate_ai_response(
        "solution",
        "Кто такой Александр Блок?",
        subject="history",
    )

    assert result == "Ответ"
    assert "tools" not in captured


def test_parse_board_solution_accepts_structured_json():
    import json

    payload = json.dumps(
        {
            "summary": "Решение",
            "steps": [
                {"text": "$$x^2=4$$", "kind": "math"},
                {"text": "$$x=\\pm2$$", "kind": "result"},
            ],
        },
        ensure_ascii=False,
    )
    text, steps = ai_module._parse_board_solution(payload)

    assert steps == [
        {"text": "$$x^2=4$$", "kind": "math"},
        {"text": "$$x=\\pm2$$", "kind": "result"},
    ]
    assert text.startswith("Решение")
    assert "$$x^2=4$$" in text


def test_parse_board_solution_falls_back_to_plain_text():
    text, steps = ai_module._parse_board_solution("Обычный ответ")

    assert text == "Обычный ответ"
    assert steps == [{"text": "Обычный ответ", "kind": "text"}]


def test_parse_board_solution_recovers_malformed_json_like_output():
    raw = (
        '"summary" "Решаем квадратное уравнение", '
        '"steps" ["text" "На доске записано $$5x^2-20=0$$", '
        '"kind" "math", "text" "$$x^2=4$$", "kind" "math", '
        '"text" "$$x=\\pm2$$", "kind" "result"]'
    )

    text, steps = ai_module._parse_board_solution(raw)

    assert [step["text"] for step in steps] == [
        "На доске записано $$5x^2-20=0$$",
        "$$x^2=4$$",
        "$$x=\\pm2$$",
    ]
    assert '"summary"' not in text
    assert '"steps"' not in text


def test_parse_board_solution_never_falls_back_to_raw_structured_envelope():
    raw = '{"summary":"broken","steps":[{"text": }]}'

    _text, steps = ai_module._parse_board_solution(raw)

    assert steps == []


def test_board_language_sanitizer_removes_cjk_for_russian():
    text, steps = ai_module._sanitize_board_language(
        "Решение: нет 实数根.",
        [{"text": "Корней нет 实数根.", "kind": "result"}],
        "ru",
    )

    assert text == "Решение: нет."
    assert steps == [{"text": "Корней нет.", "kind": "result"}]


def test_general_ai_prompt_follows_ui_locale():
    _, _, _ = ai_module._build_prompt(
        "hint",
        "2+2",
        None,
        None,
        False,
        "math",
        True,
        "ru",
    )

    en_sys, en_user, _ = ai_module._build_prompt(
        "check",
        "2+2=4",
        None,
        None,
        False,
        "math",
        True,
        "en",
    )
    assert "Answer only in English" in en_sys
    assert "Completed: NN%" in en_user
    assert "Пиши по-русски" not in en_sys

    kk_sys, kk_user, _ = ai_module._build_prompt(
        "check",
        "2+2=4",
        None,
        None,
        False,
        "math",
        True,
        "kk",
    )
    assert "Жауапты тек қазақ тілінде бер" in kk_sys
    assert "Орындалды: NN%" in kk_user
    assert "Пиши по-русски" not in kk_sys


def test_board_solution_auto_continues_until_result(monkeypatch):
    responses = [
        '{"summary":"Решение","steps":[{"text":"$$D=b^2-4ac$$","kind":"math"}]}',
        '{"summary":"Продолжение","steps":[{"text":"$$D=-84<0$$","kind":"math"},{"text":"Действительных корней нет.","kind":"result"}]}',
    ]
    calls = []

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    def fake_local_chat(client, **kwargs):
        calls.append(kwargs)
        return responses[len(calls) - 1]

    monkeypatch.setattr(ai_module, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(ai_module, "_local_chat_with_tools", fake_local_chat)
    monkeypatch.setattr(ai_module, "get_openai_key", lambda: None)
    monkeypatch.setattr(ai_module.settings, "ai_base_url", "http://localhost:11434/v1")
    monkeypatch.setattr(ai_module.settings, "ai_model", "qwen2.5:7b")

    text, steps = ai_module.generate_board_solution(
        "5x^2 - 4x + 5 = 0",
        subject="algebra",
        response_locale="ru",
    )

    assert len(calls) == 2
    assert steps[-1] == {"text": "Действительных корней нет.", "kind": "result"}
    assert "$$D=b^2-4ac$$" in text
    assert "Действительных корней нет." in text
    assert "не повторяй" in calls[1]["sys"].lower()


def test_semantic_final_step_avoids_unnecessary_continuation(monkeypatch):
    raw = (
        '{"summary":"Решение","steps":['
        '{"text":"$$D=16-100=-84$$","kind":"math"},'
        '{"text":"Итак, уравнение не имеет действительных корней.","kind":"text"}'
        ']}'
    )
    calls = []

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    def fake_local_chat(client, **kwargs):
        calls.append(kwargs)
        return raw

    monkeypatch.setattr(ai_module, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(ai_module, "_local_chat_with_tools", fake_local_chat)
    monkeypatch.setattr(ai_module, "get_openai_key", lambda: None)
    monkeypatch.setattr(ai_module.settings, "ai_base_url", "http://localhost:11434/v1")
    monkeypatch.setattr(ai_module.settings, "ai_model", "qwen2.5:7b")

    _text, steps = ai_module.generate_board_solution(
        "5x^2 - 4x + 5 = 0",
        subject="algebra",
        response_locale="ru",
    )

    assert len(calls) == 1
    assert steps[-1]["kind"] == "result"


def test_incomplete_result_tail_is_removed_and_previous_answer_promoted():
    steps = [
        {"text": "$$x_1 = 1$$", "kind": "text"},
        {"text": "$$x_2 = 2$$", "kind": "text"},
        {"text": "Добавим корректные обозначения:", "kind": "result"},
    ]

    normalized = ai_module._normalize_board_result_tail(steps, "ru")

    assert normalized == [
        {"text": "$$x_1 = 1$$", "kind": "text"},
        {"text": "$$x_2 = 2$$", "kind": "result"},
    ]


def test_board_solution_explains_a_result_the_backend_computed_first(monkeypatch):
    requests = []
    tool_call = SimpleNamespace(
        id="quad-1",
        function=SimpleNamespace(
            name="math_quadratic",
            arguments='{"equation":"5*x^2 - 4*x + 5 = 0","variable":"x"}',
        ),
    )
    responses = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=(
                            '{"summary":"Решение","steps":['
                            '{"text":"$$D=-84$$","kind":"math"},'
                            '{"text":"Действительных корней нет.","kind":"result"}'
                            ']}'
                        ),
                        tool_calls=[],
                    )
                )
            ]
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=(
                            '{"summary":"Полное решение","steps":['
                            '{"text":"$$a=5, b=-4, c=5$$","kind":"math"},'
                            '{"text":"$$D=b^2-4ac$$","kind":"math"},'
                            '{"text":"$$D=16-100=-84$$","kind":"math"},'
                            '{"text":"$$D<0$$","kind":"math"},'
                            '{"text":"Действительных корней нет.","kind":"result"}'
                            ']}'
                        ),
                        tool_calls=[],
                    )
                )
            ]
        ),
    ]

    class FakeCompletions:
        def create(self, **kwargs):
            requests.append(kwargs)
            return responses[len(requests) - 1]

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setattr(ai_module, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(ai_module, "get_openai_key", lambda: None)
    monkeypatch.setattr(ai_module.settings, "ai_base_url", "http://localhost:11434/v1")
    monkeypatch.setattr(ai_module.settings, "ai_model", "qwen2.5:7b")
    monkeypatch.setattr(ai_module.settings, "ai_tools_enabled", True)

    text, steps = ai_module.generate_board_solution(
        "Решить квадратное уравнение 5x² - 4x + 5 = 0",
        subject="алгебра",
        response_locale="ru",
    )

    # No round spent getting the model to call the tool: the computation was already done and
    # the model only explains it (the second call asks for the too-short answer in full).
    assert len(requests) == 2
    assert "tools" not in requests[0]
    assert '"discriminant"' in requests[0]["messages"][-1]["content"]
    assert steps[-1]["kind"] == "result"

def test_local_ai_recovers_pseudo_tool_call_printed_as_text(monkeypatch):
    requests = []
    responses = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=(
                            '{"name":"math_evaluate","arguments":'
                            '{"expression":"(-4)^2 - 4*5*5"}}'
                        ),
                        tool_calls=[],
                    )
                )
            ]
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="Дискриминант равен $$D=-84$$.",
                        tool_calls=[],
                    )
                )
            ]
        ),
    ]

    class FakeCompletions:
        def create(self, **kwargs):
            requests.append(kwargs)
            return responses[len(requests) - 1]

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setattr(ai_module, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(ai_module, "get_openai_key", lambda: None)
    monkeypatch.setattr(ai_module.settings, "ai_base_url", "http://localhost:11434/v1")
    monkeypatch.setattr(ai_module.settings, "ai_model", "qwen2.5:7b")
    monkeypatch.setattr(ai_module.settings, "ai_tools_enabled", True)

    result = ai_module.generate_ai_response(
        "solution",
        "Вычисли дискриминант для 5x^2 - 4x + 5 = 0",
        subject="algebra",
        response_locale="ru",
    )

    assert result == "Дискриминант равен $$D=-84$$."
    assert len(requests) == 2
    assert requests[0]["tool_choice"] == "required"
    assert "tool_choice" not in requests[1]
    assert requests[1]["messages"][-1]["role"] == "user"
    assert "math_evaluate" in requests[1]["messages"][-1]["content"]
    assert "-84" in requests[1]["messages"][-1]["content"]


def test_board_hint_returns_compact_structured_steps_without_full_answer(monkeypatch):
    captured = {}

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    def fake_local_chat(client, **kwargs):
        captured.update(kwargs)
        return (
            '{"summary":"Подсказка","steps":['
            '{"text":"Сначала найди дискриминант.","kind":"text"},'
            '{"text":"$$D=b^2-4ac$$","kind":"math"}'
            ']}'
        )

    monkeypatch.setattr(ai_module, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(ai_module, "_local_chat_with_tools", fake_local_chat)
    monkeypatch.setattr(ai_module, "get_openai_key", lambda: None)
    monkeypatch.setattr(ai_module.settings, "ai_base_url", "http://localhost:11434/v1")

    text, steps = ai_module.generate_board_response(
        "hint",
        "x^2 + 4x + 5 = 0",
        subject="алгебра",
        response_locale="ru",
    )

    assert len(steps) == 2
    assert steps[0]["text"] == "Сначала найди дискриминант."
    assert "$$D=b^2-4ac$$" in text
    assert captured["require_tool"] is False
    assert "Не раскрывай конечный ответ" in captured["sys"]


def test_board_check_requires_tools_and_returns_warning_with_score(monkeypatch):
    captured = {}

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    def fake_local_chat(client, **kwargs):
        captured.update(kwargs)
        return (
            '{"summary":"Выполнено: 60%","steps":['
            '{"text":"Ошибка: неверно вычислен дискриминант.","kind":"warning"},'
            '{"text":"$$D=16-20=-4$$","kind":"math"}'
            ']}'
        )

    monkeypatch.setattr(ai_module, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(ai_module, "_local_chat_with_tools", fake_local_chat)
    monkeypatch.setattr(ai_module, "_check_trace_covers_task", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(ai_module, "get_openai_key", lambda: None)
    monkeypatch.setattr(ai_module.settings, "ai_base_url", "http://localhost:11434/v1")

    text, steps = ai_module.generate_board_response(
        "check",
        "x^2 + 4x + 5 = 0; D=16-5=11",
        subject="алгебра",
        response_locale="ru",
    )

    assert steps[0]["kind"] == "warning"
    assert "Выполнено: 60%" in text
    assert captured["require_tool"] is True
    assert "kind=warning" in captured["sys"]


def test_loose_board_parser_preserves_warning_and_math_kinds():
    raw = (
        '{"summary":"Выполнено: 60%","steps":['
        '{"text":"Ошибка: неверный дискриминант.","kind":"warning"},'
        '{"text":"\\(D=-4\\)","kind":"math"}'
        ']}'
    )
    _text, steps = ai_module._parse_board_solution(raw)

    assert steps == [
        {"text": "Ошибка: неверный дискриминант.", "kind": "warning"},
        {"text": "\\(D=-4\\)", "kind": "math"},
    ]


def test_compact_board_check_keeps_first_warning_and_one_correction():
    steps = [
        {"text": "Сначала проверим через инструмент.", "kind": "text"},
        {"text": "Ошибка: неверно вычислен D.", "kind": "warning"},
        {"text": "$$D=16-20=-4$$", "kind": "math"},
        {"text": "Действительных корней нет.", "kind": "result"},
    ]

    assert ai_module._compact_board_check_steps(steps) == [
        {"text": "Ошибка: неверно вычислен D.", "kind": "warning"},
        {"text": "$$D=16-20=-4$$", "kind": "math"},
    ]


def test_compact_board_check_stops_when_warning_already_contains_correction():
    steps = [
        {
            "text": "Ошибка: D=11, должно быть D=16-20=-4.",
            "kind": "warning",
        },
        {"text": "$$D=11$$", "kind": "math"},
    ]

    assert ai_module._compact_board_check_steps(steps) == [
        {
            "text": "Ошибка: D=11, должно быть D=16-20=-4.",
            "kind": "warning",
        }
    ]


def test_check_kind_normalization_marks_error_text_as_warning():
    steps = [
        {"text": "Неверно вычислен дискриминант.", "kind": "text"},
        {"text": "$$D=-4$$", "kind": "math"},
    ]

    normalized = ai_module._normalize_board_check_kinds(steps)

    assert normalized[0]["kind"] == "warning"
    assert normalized[1]["kind"] == "math"


def test_hint_quality_gate_rejects_internal_tool_names():
    steps = [{"text": "Используй math_quadratic.", "kind": "math"}]
    assert ai_module._board_hint_needs_retry(steps, "ru") is True


def test_board_check_drops_impossible_perfect_score_when_warning_exists(monkeypatch):
    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    def fake_local_chat(client, **kwargs):
        return (
            '{"summary":"Выполнено: 100%","steps":['
            '{"text":"Ошибка: D=11, должно быть D=-4.","kind":"warning"}'
            ']}'
        )

    monkeypatch.setattr(ai_module, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(ai_module, "_local_chat_with_tools", fake_local_chat)
    monkeypatch.setattr(ai_module, "_check_trace_covers_task", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(ai_module, "get_openai_key", lambda: None)
    monkeypatch.setattr(ai_module.settings, "ai_base_url", "http://localhost:11434/v1")

    text, steps = ai_module.generate_board_response(
        "check",
        "x^2+4x+5=0; D=11",
        subject="алгебра",
        response_locale="ru",
    )

    assert "100%" not in text
    assert steps == [
        {"text": "Ошибка: D=11, должно быть D=-4.", "kind": "warning"}
    ]


def test_board_check_detects_result_conflicting_with_tool_trace():
    trace = [
        {
            "tool": "math_quadratic",
            "arguments": {"equation": "x^2+4*x+5=0", "variable": "x"},
            "payload": {
                "ok": True,
                "tool": "math_quadratic",
                "result": {
                    "a": {"text": "1"},
                    "b": {"text": "4"},
                    "c": {"text": "5"},
                    "discriminant": {"text": "-4"},
                    "discriminant_sign": -1,
                    "real_roots": [],
                },
            },
        }
    ]

    assert ai_module._board_check_conflicts_with_tools(
        [{"text": "Дискриминант равен 11.", "kind": "result"}],
        trace,
    ) is True
    assert ai_module._board_check_conflicts_with_tools(
        [{"text": "Ошибка: D=11, должно быть D=-4.", "kind": "warning"}],
        trace,
    ) is False


def test_board_check_verifies_wrong_final_result_against_tool_trace(monkeypatch):
    trace_payload = {
        "ok": True,
        "tool": "math_quadratic",
        "category": "math",
        "result": {
            "a": {"text": "1", "latex": "1"},
            "b": {"text": "4", "latex": "4"},
            "c": {"text": "5", "latex": "5"},
            "discriminant": {"text": "-4", "latex": "-4"},
            "discriminant_sign": -1,
            "real_roots": [],
            "has_real_roots": False,
        },
    }

    def fake_local_chat(client, **kwargs):
        kwargs["tool_trace"].append({
            "tool": "math_quadratic",
            "arguments": {"equation": "x^2+4*x+5=0", "variable": "x"},
            "payload": trace_payload,
        })
        return (
            '{"summary":"Выполнено: 60%","steps":['
            '{"text":"Дискриминант равен 11.","kind":"result"}'
            ']}'
        )

    verifier_response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content=(
                        '{"summary":"Выполнено: 60%","steps":['
                        '{"text":"Ошибка: D=11, должно быть D=-4.","kind":"warning"}'
                        ']}'
                    )
                )
            )
        ]
    )

    class FakeCompletions:
        def create(self, **kwargs):
            return verifier_response

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setattr(ai_module, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(ai_module, "_local_chat_with_tools", fake_local_chat)
    monkeypatch.setattr(ai_module, "get_openai_key", lambda: None)
    monkeypatch.setattr(ai_module.settings, "ai_base_url", "http://localhost:11434/v1")

    text, steps = ai_module.generate_board_response(
        "check",
        "x^2+4x+5=0; D=11",
        subject="алгебра",
        response_locale="ru",
    )

    assert "D=-4" in text
    assert "Дискриминант равен 11" not in text
    assert steps == [
        {"text": "Ошибка: D=11, должно быть D=-4.", "kind": "warning"}
    ]


def _successful_trace(tool: str, result: dict):
    return [{
        "tool": tool,
        "arguments": {},
        "payload": {
            "ok": True,
            "tool": tool,
            "category": "math",
            "result": result,
        },
    }]


def test_reference_tool_policy_rejects_evaluate_for_equation():
    wrong_trace = _successful_trace(
        "math_evaluate",
        {
            "expression": {"text": "13"},
            "result": {"text": "13.0000000000000"},
        },
    )
    assert ai_module._check_task_kind(
        "Решить 2x+3=11; Ответ: x=5",
        "алгебра",
    ) == "equation"
    assert ai_module._check_trace_covers_task(
        "Решить 2x+3=11; Ответ: x=5",
        "алгебра",
        wrong_trace,
    ) is False


def test_marked_answer_verdict_linear_equation_wrong():
    trace = _successful_trace(
        "math_solve",
        {
            "equation": {"text": "Eq(2*x + 3, 11)"},
            "variable": "x",
            "solutions": [{"text": "4", "latex": "4"}],
        },
    )
    verdict = ai_module._marked_answer_verdict(
        "Решить 2x + 3 = 11; Ответ: x = 5",
        "алгебра",
        trace,
    )
    assert verdict == {
        "correct": False,
        "actual": "x = 5",
        "expected": "4",
        "kind": "solution_set",
    }


def test_marked_answer_verdict_arithmetic_wrong():
    trace = _successful_trace(
        "math_evaluate",
        {
            "expression": {"text": "15"},
            "result": {"text": "15.0000000000000", "latex": "15.0"},
        },
    )
    verdict = ai_module._marked_answer_verdict(
        "Вычислить 48/6 + 7; Ответ: 14",
        "математика",
        trace,
    )
    assert verdict and verdict["correct"] is False
    assert verdict["expected"].startswith("15")


def test_marked_answer_verdict_derivative_correct_symbolically():
    trace = _successful_trace(
        "math_differentiate",
        {
            "input": {"text": "x**3 + 2*x"},
            "variable": "x",
            "order": 1,
            "result": {"text": "3*x**2 + 2", "latex": "3 x^{2} + 2"},
        },
    )
    verdict = ai_module._marked_answer_verdict(
        "Найти производную y=x^3+2x; Ответ: y' = 2 + 3x^2",
        "алгебра",
        trace,
    )
    assert verdict and verdict["correct"] is True


def test_marked_answer_verdict_integral_wrong():
    trace = _successful_trace(
        "math_integrate",
        {
            "input": {"text": "2*x"},
            "variable": "x",
            "bounds": [{"text": "0"}, {"text": "3"}],
            "result": {"text": "9", "latex": "9"},
        },
    )
    verdict = ai_module._marked_answer_verdict(
        "Вычислить интеграл от 0 до 3 функции 2x dx; Ответ: 8",
        "алгебра",
        trace,
    )
    assert verdict and verdict["correct"] is False
    assert verdict["expected"] == "9"


def test_marked_answer_verdict_expand_wrong_symbolically():
    trace = _successful_trace(
        "math_expand",
        {
            "input": {"text": "(x + 2)**2"},
            "result": {"text": "x**2 + 4*x + 4", "latex": "x^{2} + 4 x + 4"},
        },
    )
    verdict = ai_module._marked_answer_verdict(
        "Раскрыть скобки (x+2)^2; Ответ: x^2 + 4",
        "алгебра",
        trace,
    )
    assert verdict and verdict["correct"] is False


def test_marked_answer_verdict_physics_unit_conversion_wrong():
    trace = [{
        "tool": "physics_convert_unit",
        "arguments": {"value": 72, "from_unit": "km/h", "to_unit": "m/s"},
        "payload": {
            "ok": True,
            "tool": "physics_convert_unit",
            "category": "physics",
            "result": {
                "value": 72,
                "from_unit": "km/h",
                "to_unit": "m/s",
                "result": 20.0,
            },
        },
    }]
    verdict = ai_module._marked_answer_verdict(
        "Перевести 72 km/h в m/s; Ответ: 18 m/s",
        "физика",
        trace,
    )
    assert verdict and verdict["correct"] is False
    assert verdict["expected"] == "20 m/s"


def test_marked_answer_verdict_system_equations():
    trace = [{
        "tool": "math_solve_system",
        "arguments": {"equations": ["x+y=7", "x-y=1"], "variables": ["x", "y"]},
        "payload": {
            "ok": True,
            "tool": "math_solve_system",
            "category": "math",
            "result": {
                "variables": ["x", "y"],
                "solutions": [{
                    "x": {"text": "4", "latex": "4"},
                    "y": {"text": "3", "latex": "3"},
                }],
            },
        },
    }]
    correct = ai_module._marked_answer_verdict(
        "Решить систему x+y=7, x-y=1; Ответ: y=3, x=4",
        "алгебра",
        trace,
    )
    wrong = ai_module._marked_answer_verdict(
        "Решить систему x+y=7, x-y=1; Ответ: x=5, y=2",
        "алгебра",
        trace,
    )
    assert correct and correct["correct"] is True
    assert wrong and wrong["correct"] is False


def test_marked_answer_verdict_inequality_equivalent_orientation():
    trace = [{
        "tool": "math_solve_inequalities",
        "arguments": {"inequalities": ["2*x-3>5"], "variable": "x"},
        "payload": {
            "ok": True,
            "tool": "math_solve_inequalities",
            "category": "math",
            "result": {
                "variable": "x",
                "result": {"text": "(4 < x) & (x < oo)", "latex": "4 < x"},
            },
        },
    }]
    verdict = ai_module._marked_answer_verdict(
        "Решить неравенство 2x-3>5; Ответ: x>4",
        "алгебра",
        trace,
    )
    assert verdict and verdict["correct"] is True


def test_marked_answer_verdict_percent_and_geometry():
    percent_trace = [{
        "tool": "math_percent",
        "arguments": {"operation": "percent_of", "value": 240, "percent": 15},
        "payload": {
            "ok": True,
            "tool": "math_percent",
            "category": "math",
            "result": {"operation": "percent_of", "value": 240.0, "percent": 15, "result": 36.0},
        },
    }]
    percent = ai_module._marked_answer_verdict(
        "Найти 15% от 240; Ответ: 36",
        "математика",
        percent_trace,
    )
    assert percent and percent["correct"] is True

    geometry_trace = [{
        "tool": "geometry_compute",
        "arguments": {"kind": "triangle_sides", "values": {"a": 3, "b": 4, "c": 5}},
        "payload": {
            "ok": True,
            "tool": "geometry_compute",
            "category": "math",
            "result": {
                "kind": "triangle_sides",
                "area": {"text": "6", "latex": "6"},
                "perimeter": {"text": "12", "latex": "12"},
            },
        },
    }]
    geometry = ai_module._marked_answer_verdict(
        "У треугольника стороны 3, 4, 5. Найти площадь; Ответ: 6",
        "геометрия",
        geometry_trace,
    )
    assert geometry and geometry["correct"] is True


def test_board_sanitizer_removes_internal_tool_language():
    text, steps = ai_module._sanitize_board_language(
        "Воспользуемся инструментом для вычисления. S=6",
        [{"text": "S=6. Воспользуемся инструментом для вычисления.", "kind": "result"}],
        "ru",
    )
    assert "инструмент" not in text.lower()
    assert "инструмент" not in steps[0]["text"].lower()


def test_verified_board_result_removes_nested_json_and_hallucinated_tail():
    steps = [
        {
            "text": r'{\"summary\":\"15% от 240\",\"steps\":[]}',
            "kind": "text",
        },
        {"text": "0.15 * 240", "kind": "math"},
        {"text": "36", "kind": "result"},
        {"text": "5.4", "kind": "result"},
    ]
    reference = {"kind": "numeric", "value": "36", "display": "36"}

    result = ai_module._enforce_verified_board_result(steps, reference)

    assert result == [
        {"text": "0.15 * 240", "kind": "math"},
        {"text": "36", "kind": "result"},
    ]


def test_verified_board_result_overrides_wrong_terminal_result():
    steps = [
        {"text": "2x > 8", "kind": "math"},
        {"text": "x > 3", "kind": "result"},
    ]
    reference = {"kind": "inequality", "value": "4 < x", "display": "x > 4"}

    result = ai_module._enforce_verified_board_result(steps, reference)

    assert result[-1] == {"text": "x > 4", "kind": "result"}
    assert all(step["text"] != "x > 3" for step in result)


def test_verified_terminal_result_removes_nested_json_and_false_trailing_result():
    steps = [
        {
            "text": r'{\"summary\":\"Найти 15% от 240\",\"steps\":[{\"text\":\"36\",\"kind\":\"result\"}]}',
            "kind": "text",
        },
        {"text": "15% от 240", "kind": "text"},
        {"text": "36", "kind": "result"},
        {"text": "5.4", "kind": "result"},
    ]
    reference = {"kind": "numeric", "value": "36.0", "display": "36"}

    cleaned = ai_module._enforce_verified_board_result(steps, reference)

    assert cleaned[-1] == {"text": "36", "kind": "result"}
    assert all("5.4" not in step["text"] for step in cleaned)
    assert all("summary" not in step["text"] for step in cleaned)


def test_marked_answer_verdict_inequality_wrong():
    trace = _successful_trace(
        "math_solve_inequalities",
        {
            "inequalities": [{"text": "2*x - 3 > 5"}],
            "variable": "x",
            "result": {"text": "4 < x", "latex": "4 < x"},
        },
    )
    verdict = ai_module._marked_answer_verdict(
        "Решить неравенство 2x-3>5; Ответ: x>5",
        "алгебра",
        trace,
    )
    assert verdict and verdict["correct"] is False
    assert verdict["expected"] in {"x > 4", "4 < x"}


def test_marked_answer_verdict_probability_wrong():
    trace = _successful_trace(
        "math_probability",
        {
            "kind": "classical",
            "favorable": 3,
            "total": 8,
            "result": {"text": "3/8", "latex": "\\frac{3}{8}"},
            "decimal": 0.375,
        },
    )
    verdict = ai_module._marked_answer_verdict(
        "В урне 3 красных и 5 синих шаров. Найти вероятность красного; Ответ: 1/2",
        "математика",
        trace,
    )
    assert verdict and verdict["correct"] is False
    assert verdict["expected"] == "3/8"


def test_marked_answer_verdict_trig_correct_exactly():
    trace = _successful_trace(
        "math_trig_value",
        {
            "function": "sin",
            "angle": {"text": "30"},
            "unit": "degrees",
            "result": {"text": "1/2", "latex": "\\frac{1}{2}"},
            "decimal": 0.5,
        },
    )
    verdict = ai_module._marked_answer_verdict(
        "Найти sin 30 градусов; Ответ: 0.5",
        "алгебра",
        trace,
    )
    assert verdict and verdict["correct"] is True


def test_marked_answer_verdict_geometry_wrong():
    trace = _successful_trace(
        "geometry_compute",
        {
            "kind": "triangle_sides",
            "perimeter": {"text": "12", "latex": "12"},
            "semiperimeter": {"text": "6", "latex": "6"},
            "area": {"text": "6", "latex": "6"},
        },
    )
    verdict = ai_module._marked_answer_verdict(
        "У треугольника стороны 3, 4 и 5. Найти площадь; Ответ: 5",
        "геометрия",
        trace,
    )
    assert verdict and verdict["correct"] is False
    assert verdict["expected"] == "6"


def test_marked_answer_verdict_system_correct():
    trace = _successful_trace(
        "math_solve_system",
        {
            "equations": [],
            "variables": ["x", "y"],
            "solutions": [{
                "x": {"text": "4", "latex": "4"},
                "y": {"text": "3", "latex": "3"},
            }],
        },
    )
    verdict = ai_module._marked_answer_verdict(
        "Решить систему x+y=7, x-y=1; Ответ: y=3, x=4",
        "алгебра",
        trace,
    )
    assert verdict and verdict["correct"] is True


def test_repeated_problem_step_is_removed_from_board_solution():
    problem = "У треугольника стороны 3, 4 и 5. Найти площадь."
    steps = [
        {"text": "$$S=6$$", "kind": "math"},
        {"text": problem, "kind": "text"},
        {"text": "$$S=6$$", "kind": "result"},
    ]
    cleaned = ai_module._strip_repeated_problem_steps(steps, problem)
    assert len(cleaned) == 2
    assert all(step["text"] != problem for step in cleaned)


def test_full_board_solution_prompt_requires_visible_work(monkeypatch):
    calls = []

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    def fake_local_chat(client, **kwargs):
        calls.append(kwargs)
        return (
            '{"summary":"Решение","steps":['
            '{"text":"Шаг 1","kind":"text"},'
            '{"text":"Шаг 2","kind":"math"},'
            '{"text":"Шаг 3","kind":"math"},'
            '{"text":"Шаг 4","kind":"math"},'
            '{"text":"Ответ","kind":"result"}'
            ']}'
        )

    monkeypatch.setattr(ai_module, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(ai_module, "_local_chat_with_tools", fake_local_chat)
    monkeypatch.setattr(ai_module, "get_openai_key", lambda: None)
    monkeypatch.setattr(ai_module.settings, "ai_base_url", "http://localhost:11434/v1")

    _text, steps = ai_module.generate_board_solution(
        "Вычислить определенный интеграл от 0 до 4 функции 3x^2+1 dx",
        subject="алгебра",
        response_locale="ru",
    )

    assert len(steps) == 5
    prompt = calls[0]["sys"]
    assert "7-14" in prompt
    assert "НЕ пропускай существенные преобразования" in prompt
    assert "область определения интегранда" in prompt
    assert "первообразную" in prompt
    assert "подстановку обоих пределов" in prompt


def test_board_actions_parser_accepts_safe_visual_actions():
    raw = (
        '{"summary":"ok","steps":[{"text":"done","kind":"result"}],'
        '"board_actions":['
        '{"type":"add_graph","expressions":["x^2","sin(x)"],"x_min":-5,"x_max":5},'
        '{"type":"add_shape","shape":"triangle","x":10,"y":20,"width":40,"height":30},'
        '{"type":"update_graph","target_id":"graph-1","expressions":["x^3"]}'
        ']}'
    )
    actions = ai_module._parse_board_actions(raw)
    assert [item["type"] for item in actions] == ["add_graph", "add_shape", "update_graph"]
    assert actions[0]["expressions"] == ["x^2", "sin(x)"]
    assert actions[1]["shape"] == "triangle"
    assert actions[2]["target_id"] == "graph-1"


def test_board_actions_parser_sanitizes_graph_expression_from_model_prose():
    raw = (
        '{"board_actions":['
        '{"type":"add_graph","expressions":["y=x^2 и рядом нарисуй треугольник"]}'
        ']}'
    )
    actions = ai_module._parse_board_actions(raw)
    assert actions == [{"type": "add_graph", "expressions": ["x^2"]}]


def test_board_actions_parser_rejects_unknown_or_unbounded_payloads():
    raw = '{"board_actions":[{"type":"shell","command":"rm -rf /"},' \
          '{"type":"add_shape","shape":"triangle","x":999,"y":-50}]}'
    actions = ai_module._parse_board_actions(raw)
    assert actions == [{"type": "add_shape", "shape": "triangle", "x": 100.0, "y": 0.0}]


def test_visual_board_request_uses_deterministic_graph_and_shape_fallback():
    problem = "Построй графики y=x² и y=sin(x) и нарисуй треугольник."
    assert ai_module._is_visual_board_request(problem) is True
    actions = ai_module._fallback_visual_board_actions(problem)
    assert actions[0]["type"] == "add_graph"
    assert actions[0]["expressions"] == ["x^2", "sin(x)"]
    assert actions[1]["type"] == "add_shape"
    assert actions[1]["shape"] == "triangle"


def test_visual_fallback_stops_graph_expression_before_adjacent_shape_request():
    problem = "Построй на доске график y=x^2 и рядом нарисуй треугольник."
    actions = ai_module._fallback_visual_board_actions(problem)
    assert actions[0]["type"] == "add_graph"
    assert actions[0]["expressions"] == ["x^2"]
    assert actions[1]["type"] == "add_shape"
    assert actions[1]["shape"] == "triangle"


def test_visual_board_request_does_not_capture_ordinary_equation_solution():
    assert ai_module._is_visual_board_request("Реши уравнение x^2-5x+6=0") is False


def test_solve_and_plot_request_requires_full_solution_path():
    problem = "Реши уравнение 5x^2 + 4x - 9 = 0 и построй график."
    assert ai_module._is_visual_board_request(problem) is True
    assert ai_module._visual_request_requires_solution(problem) is True


def test_zero_form_equation_graph_fallback_uses_left_side_as_function():
    problem = "5x^2 + 4x - 9 = 0\nПострой график"
    actions = ai_module._fallback_visual_board_actions(problem)
    assert actions[0]["type"] == "add_graph"
    assert actions[0]["expressions"] == ["5*x^2 + 4*x - 9"]


def test_solve_and_plot_quadratic_uses_fast_deterministic_path(monkeypatch):
    def fail_visual_plan(*args, **kwargs):
        raise AssertionError("visual planner must not be used for solve+plot quadratic")

    monkeypatch.setattr(ai_module, "_generate_visual_board_plan", fail_visual_plan)

    text, steps, actions = ai_module.generate_board_solution(
        "5x^2 + 4x - 9 = 0 реши и построй график",
        subject="алгебра",
        response_locale="ru",
        include_actions=True,
        board_state={"stroke_count": 0, "strokes": [], "graphs": []},
    )

    assert len(steps) >= 9
    assert steps[-1]["kind"] == "result"
    assert any("16+180=196" in step["text"] for step in steps)
    assert any("\\sqrt{196}=14" in step["text"] for step in steps)
    assert any("x_1" in step["text"] and "=1" in step["text"] for step in steps)
    assert any("x_2" in step["text"] and "9}{5" in step["text"] for step in steps)
    assert actions == [{
        "type": "add_graph",
        "expressions": ["5*x^2 + 4*x - 9"],
        "x_min": -10.0,
        "x_max": 10.0,
        "y_min": -10.0,
        "y_max": 10.0,
        "x": 8.0,
        "y": 8.0,
        "width": 58.0,
        "height": 58.0,
    }]
    assert "16+180=196" in text


def test_verified_quadratic_steps_recover_when_structured_response_is_broken():
    trace = [{
        "tool": "math_quadratic",
        "payload": {
            "ok": True,
            "result": {
                "variable": "x",
                "a": {"text": "5", "latex": "5"},
                "b": {"text": "4", "latex": "4"},
                "c": {"text": "-9", "latex": "-9"},
                "discriminant": {"text": "196", "latex": "196"},
                "has_real_roots": True,
                "real_roots": [
                    {"text": "-9/5", "latex": "- \\frac{9}{5}"},
                    {"text": "1", "latex": "1"},
                ],
            },
        },
    }]
    steps = ai_module._verified_quadratic_board_steps(trace, "ru")
    assert steps is not None
    assert len(steps) >= 9
    assert any("196" in step["text"] for step in steps)
    assert any("16+180=196" in step["text"] for step in steps)
    assert any("\\sqrt{196}=14" in step["text"] for step in steps)
    assert steps[-1]["kind"] == "result"
    assert "- \\frac{9}{5}" in steps[-1]["text"]
    assert "1" in steps[-1]["text"]


def test_multi_task_full_solution_solves_every_labeled_problem(monkeypatch):
    def fail_model(*args, **kwargs):
        raise AssertionError("standard quadratic batch should not need the LLM")

    monkeypatch.setattr(ai_module, "_local_chat_with_tools", fail_model)

    text, steps, actions = ai_module.generate_board_solution(
        """Задание 1:
x^2 - 5x + 6 = 0

Задание 2:
9x^2 + 11x + 3 = 3""",
        subject="алгебра",
        response_locale="ru",
        include_actions=True,
        board_state={"stroke_count": 0, "strokes": [], "graphs": []},
    )

    headings = [step["text"] for step in steps if step["text"].startswith("Задание ")]
    results = [step["text"] for step in steps if step["kind"] == "result"]

    assert headings == ["Задание 1", "Задание 2"]
    assert len(results) == 2
    assert any("x_1=3" in result and "x_2=2" in result for result in results)
    assert any(
        "x_1=0" in result
        and "11}{9" in result
        and "\\approx-1.222" in result
        for result in results
    )
    assert actions == []
    assert "Задание 1" in text
    assert "Задание 2" in text


def test_plain_quadratic_full_solution_uses_detailed_deterministic_path(monkeypatch):
    def fail_model(*args, **kwargs):
        raise AssertionError("LLM must not be needed for a standard quadratic")

    monkeypatch.setattr(ai_module, "_local_chat_with_tools", fail_model)

    text, steps, actions = ai_module.generate_board_solution(
        "5x^2 + 4x - 9 = 0",
        subject="алгебра",
        response_locale="ru",
        include_actions=True,
        board_state={"stroke_count": 0, "strokes": [], "graphs": []},
    )

    assert actions == []
    assert len(steps) >= 9
    assert steps[0]["text"] == "Коэффициенты квадратного уравнения:"
    assert any("D=b^2-4ac" in step["text"] for step in steps)
    assert any("x_1" in step["text"] for step in steps)
    assert any("x_2" in step["text"] for step in steps)
    assert steps[-1]["kind"] == "result"
    assert "Ответ" in steps[-1]["text"]
    assert "196" in text


def test_quadratic_check_accepts_correct_work_without_llm(monkeypatch):
    def fail_model(*args, **kwargs):
        raise AssertionError("LLM must not judge verified quadratic arithmetic")

    monkeypatch.setattr(ai_module, "_local_chat_with_tools", fail_model)
    problem = """5x^2 + 4x - 9 = 0
D = 16 + 4 * 5 * 9 = 196
x1 = (-4 + 14) / 10 = 1
x₂ = (-4 - 14) / 10 = -1,8"""

    text, steps = ai_module.generate_board_response(
        "check",
        problem,
        subject="алгебра",
        response_locale="ru",
    )

    assert len(steps) == 3
    assert all(step["kind"] != "warning" for step in steps)
    assert "D = 196" in steps[0]["text"]
    assert "x_1 = 1" in steps[1]["text"]
    assert "x_2 = -1.8" in steps[1]["text"]
    assert steps[-1]["text"] == "Решение выполнено правильно."
    assert "правильно" in text


def test_formatting_only_check_feedback_is_rejected_for_retry():
    steps = [{"text": "Нет финального ответа.", "kind": "warning"}]

    assert ai_module._board_check_is_formatting_only(steps) is True
    assert ai_module._board_check_needs_retry(
        "Нет финального ответа.",
        steps,
        "ru",
    ) is True


def test_quadratic_check_catches_wrong_root_arithmetic_without_llm(monkeypatch):
    def fail_model(*args, **kwargs):
        raise AssertionError("LLM must not judge verified quadratic arithmetic")

    monkeypatch.setattr(ai_module, "_local_chat_with_tools", fail_model)
    problem = """5x^2 + 4x - 9 = 0
D = 16 + 4 * 5 * 9 = 196
x_1 = (-4 + 14) / 30 = 1
x_2 = (-4 - 14) / 10 = -1.8"""

    text, steps = ai_module.generate_board_response(
        "check",
        problem,
        subject="алгебра",
        response_locale="ru",
    )

    assert len(steps) == 1
    assert steps[0]["kind"] == "warning"
    assert "(-4 + 14) / 30" in steps[0]["text"]
    assert "не равно 1" in steps[0]["text"]
    assert "Проверь арифметику" in text


def test_board_actions_parser_supports_stroke_move_and_delete():
    raw = (
        '{"board_actions":['
        '{"type":"move_strokes","indexes":[3,1,3,-1],"dx":140,"dy":-150},'
        '{"type":"delete_strokes","indexes":[4,2,4]}'
        ']}'
    )
    actions = ai_module._parse_board_actions(raw)
    assert actions == [
        {"type": "move_strokes", "indexes": [1, 3], "dx": 100.0, "dy": -100.0},
        {"type": "delete_strokes", "indexes": [2, 4]},
    ]


def test_structured_ocr_notation_preserves_math_task_type():
    assert ai_module._check_task_kind("int_[0]^[1](cos(x)+x^2) dx", "алгебра") == "integral"
    assert ai_module._check_task_kind("∫_0^1 (cos(x)+x^2) dx", "алгебра") == "integral"
    assert ai_module._check_task_kind("\\int_{0}^{1}(cos(x)+x^2) dx", "алгебра") == "integral"
    assert ai_module._check_task_kind("lim_(x->0) sin(x)/x", "алгебра") == "limit"
    assert ai_module._check_task_kind("\\lim_{x->0} sin(x)/x", "алгебра") == "limit"
    assert ai_module._check_task_kind("d/dx (x^2 + sin(x))", "алгебра") == "derivative"
    assert ai_module._check_task_kind("f'(x) = 3x^2", "алгебра") == "derivative"
    assert ai_module._check_task_kind("{ x+y=3\n  x-y=1", "алгебра") == "system"
    assert ai_module._check_task_kind("2x+1 >= 7", "алгебра") == "inequality"


def test_board_solution_direct_integral_uses_ai_only_for_explanations(monkeypatch):
    def fail_tool_loop(*args, **kwargs):
        raise AssertionError("structured definite integral should bypass the tool loop")

    explanations = [
        "Находим первообразную подынтегральной функции.",
        "Применяем формулу Ньютона Лейбница.",
        "Подставляем верхний предел.",
        "Подставляем нижний предел.",
        "Вычитаем полученные значения.",
        "Записываем окончательный ответ.",
    ]

    class FakeCompletions:
        def create(self, **kwargs):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {"explanations": explanations},
                                ensure_ascii=False,
                            )
                        )
                    )
                ]
            )

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setattr(ai_module, "_local_chat_with_tools", fail_tool_loop)
    monkeypatch.setattr(ai_module, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(ai_module.settings, "ai_base_url", "http://localhost:11434/v1")

    text, steps, actions = ai_module.generate_board_solution(
        r"\int_{0}^{rac{1}{2}} x dx",
        subject="алгебра",
        response_locale="ru",
        include_actions=True,
        board_state={"stroke_count": 0, "strokes": [], "graphs": []},
    )

    assert actions == []
    assert steps[0] == {"text": explanations[0], "kind": "text"}
    assert len(steps) == 12
    assert steps[-1]["kind"] == "result"
    assert "\\frac{1}{8}" in text


def test_board_solution_falls_back_to_verified_integral_when_model_finalization_is_empty(monkeypatch):
    class FakeOpenAI:
        def __init__(self, **kwargs):
            pass

    def fake_local_chat(*args, **kwargs):
        kwargs["tool_trace"].append({
            "tool": "math_integrate",
            "arguments": {
                "expression": "x",
                "variable": "x",
                "lower": "0",
                "upper": "1",
            },
            "payload": {
                "ok": True,
                "tool": "math_integrate",
                "result": {
                    "input": {"text": "x", "latex": "x"},
                    "variable": "x",
                    "bounds": [
                        {"text": "0", "latex": "0"},
                        {"text": "1", "latex": "1"},
                    ],
                    "domain_valid": True,
                    "antiderivative": {"text": "x**2/2", "latex": "\\frac{x^2}{2}"},
                    "upper_value": {"text": "1/2", "latex": "\\frac{1}{2}"},
                    "lower_value": {"text": "0", "latex": "0"},
                    "result": {"text": "1/2", "latex": "\\frac{1}{2}"},
                },
            },
        })
        return ""

    monkeypatch.setattr(ai_module, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(ai_module, "get_openai_key", lambda: None)
    monkeypatch.setattr(ai_module.settings, "ai_base_url", "http://localhost:11434/v1")
    monkeypatch.setattr(ai_module, "_local_chat_with_tools", fake_local_chat)

    text, steps, actions = ai_module.generate_board_solution(
        "int_[0]^[1](x) dx",
        subject="алгебра",
        response_locale="ru",
        include_actions=True,
        board_state={"stroke_count": 0, "strokes": [], "graphs": []},
    )

    assert actions == []
    assert any("F(x)" in step["text"] for step in steps)
    assert steps[-1]["kind"] == "result"
    assert "\\frac{1}{2}" in text


def test_solution_retries_when_model_uses_wrong_tool_for_detected_task(monkeypatch):
    calls = []

    class FakeOpenAI:
        def __init__(self, **kwargs):
            pass

    def fake_local_chat(*args, **kwargs):
        calls.append(kwargs["sys"])
        trace = kwargs["tool_trace"]
        if len(calls) == 1:
            trace.append({
                "tool": "math_evaluate",
                "payload": {"ok": True, "result": {"text": "2*x"}},
            })
        else:
            trace.append({
                "tool": "math_simplify",
                "payload": {"ok": True, "result": {"text": "2*x", "latex": "2x"}},
            })
        return (
            '{"summary":"ok","steps":['
            '{"text":"Упростим выражение.","kind":"text"},'
            '{"text":"$$x+x=2x$$","kind":"math"},'
            '{"text":"Ответ: $$2x$$","kind":"result"}]}'
        )

    monkeypatch.setattr(ai_module, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(ai_module, "get_openai_key", lambda: None)
    monkeypatch.setattr(ai_module.settings, "ai_base_url", "http://localhost:11434/v1")
    monkeypatch.setattr(ai_module, "_local_chat_with_tools", fake_local_chat)

    text, steps, actions = ai_module.generate_board_solution(
        "Упрости x+x",
        subject="алгебра",
        response_locale="ru",
        include_actions=True,
        board_state={"stroke_count": 0, "strokes": [], "graphs": []},
    )

    assert actions == []
    assert len(calls) == 2
    assert "тип исходной задачи уже определён" in calls[1]
    assert "math_simplify" in calls[1]
    assert steps[-1]["kind"] == "result"
    assert "2x" in text


def test_visual_fallback_updates_single_known_graph_instead_of_adding_duplicate():
    state = {"graphs": [{"id": "graph-1", "expressions": ["x^2"]}]}
    actions = ai_module._fallback_visual_board_actions(
        "Перемести существующий график вправо и замени его функцию на y=x^3.",
        state,
    )
    assert actions == [{
        "type": "update_graph",
        "target_id": "graph-1",
        "expressions": ["x^3"],
        "x": 70.0,
    }]


def test_visual_fallback_deletes_only_an_unambiguous_graph():
    state = {"graphs": [{"id": "graph-1"}]}
    assert ai_module._fallback_visual_board_actions("Удали график.", state) == [
        {"type": "delete_graph", "target_id": "graph-1"},
    ]


def _reply(content=None, tool_calls=None, finish_reason="stop"):
    return SimpleNamespace(choices=[SimpleNamespace(
        message=SimpleNamespace(content=content, tool_calls=tool_calls or []),
        finish_reason=finish_reason,
    )])


def _use_fake_ai(monkeypatch, responses, requests):
    class FakeCompletions:
        def create(self, **kwargs):
            requests.append(kwargs)
            return responses[min(len(requests), len(responses)) - 1]

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setattr(ai_module, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(ai_module, "get_openai_key", lambda: None)
    monkeypatch.setattr(ai_module.settings, "ai_base_url", "http://localhost:11434/v1")
    monkeypatch.setattr(ai_module.settings, "ai_model", "qwen")
    monkeypatch.setattr(ai_module.settings, "ai_tools_enabled", True)


def test_a_task_no_tool_fits_is_answered_without_tools_not_failed(monkeypatch):
    # sin α + sin β: the model reaches for a numeric tool, which cannot take symbols, twice.
    def bad_call(n):
        return SimpleNamespace(id=f"call-{n}", function=SimpleNamespace(
            name="math_trig_value", arguments=json.dumps({"function": "sin", "angle": f"alpha{n}", "unit": "radians"})))
    requests = []
    _use_fake_ai(monkeypatch, [
        _reply(tool_calls=[bad_call(1)]),
        _reply(tool_calls=[bad_call(2)]),
        _reply("Здесь нечего вычислять: это выражение, а не уравнение."),
    ], requests)

    result = ai_module.generate_ai_response("check", r"\sin \alpha + \sin \beta", subject="algebra")

    assert result == "Здесь нечего вычислять: это выражение, а не уравнение."
    assert len(requests) == 3
    assert "tools" not in requests[2]


def test_a_third_answer_without_a_tool_ends_the_tool_rounds(monkeypatch):
    requests = []
    _use_fake_ai(monkeypatch, [
        _reply("Ответ без инструмента"),
        _reply("Снова ответ без инструмента"),
        _reply("И снова без инструмента"),
        _reply("Полный ответ"),
    ], requests)

    result = ai_module.generate_ai_response("check", r"\sin \alpha + \sin \beta", subject="algebra")

    # A check needs the tool: two reminders to use one, then a full answer without tools instead
    # of more rounds and a 503. The rounds before a tool are capped, so their text is not shown.
    assert result == "Полный ответ"
    assert len(requests) == 4
    assert requests[0]["max_tokens"] == ai_module.PRE_TOOL_MAX_TOKENS
    assert requests[3]["max_tokens"] > ai_module.PRE_TOOL_MAX_TOKENS
    assert "tools" not in requests[3]


def test_without_reminders_a_text_answer_is_written_in_full_at_once(monkeypatch):
    requests = []
    _use_fake_ai(monkeypatch, [
        _reply("Начало ответа без инструмента", finish_reason="length"),
        _reply("Полный ответ"),
        _reply("Лишний раунд"),
    ], requests)
    client = ai_module.OpenAI()

    result = ai_module._local_chat_with_tools(
        client,
        sys="system",
        user=r"Реши неравенство 5^{x-1} < 25",
        max_tokens=2000,
        subject="algebra",
        require_tool=True,
        tool_reminders=0,
    )

    # A solution does not wait through reminders (10-17 s each): one more request writes it.
    assert result == "Полный ответ"
    assert len(requests) == 2
    assert requests[0]["max_tokens"] == ai_module.PRE_TOOL_MAX_TOKENS
    assert "tools" not in requests[1]


def test_the_models_own_step_numbers_are_dropped():
    _text, steps = ai_module._parse_board_solution(
        '{"summary":"","steps":[{"text":"1. Теорема Пифагора","kind":"text"},{"text":"2) 10","kind":"result"}]}'
    )
    assert [step["text"] for step in steps] == ["Теорема Пифагора", "10"]


def test_the_backend_reads_and_runs_the_computation_of_common_tasks():
    cases = {
        "Решите уравнение x^2 - 5x + 6 = 0": ("math_quadratic", "x"),
        "Решите систему: 2x + y = 7, x - y = 2": ("math_solve_system", None),
        r"Найдите производную f(x) = x^3 \cdot \sin x": ("math_differentiate", "x**3*cos(x) + 3*x**2*sin(x)"),
        "Упростите: \\sin^2 x + \\cos^2 x + \\tan x \\cdot \\cot x\nОтвет: 2": ("math_simplify", "2"),
        "Разложите на множители x^2 - 9": ("math_factor", "(x - 3)*(x + 3)"),
    }
    for problem, (tool, expected) in cases.items():
        trace = ai_module._prerun_reference_tool(problem, "algebra")
        assert [item["tool"] for item in trace] == [tool], problem
        result = trace[0]["payload"]["result"]
        if tool in {"math_differentiate", "math_simplify", "math_factor"}:
            assert f"'text': '{expected}'" in str(result), (problem, result)


def test_student_work_below_the_task_is_not_read_as_the_task():
    trace = ai_module._prerun_reference_tool(
        "Решите уравнение x^2 - 5x + 6 = 0\nD = 25 + 24 = 49\nx1 = (5 + 7)/2 = 6", "algebra"
    )
    assert trace and trace[0]["arguments"] == {"equation": "x^2 - 5x + 6=0"}


def test_a_task_in_words_is_left_to_the_model():
    assert ai_module._prerun_reference_tool("Тело падает с высоты 45 м. Сколько времени оно падает?", "physics") == []


def test_functions_without_brackets_are_read_as_functions():
    assert ai_module._tool_expression(r"\tan x \cdot \cot x") == "tan(x) * cot(x)"
    assert ai_module._tool_expression("tg x + ctg 2x") == "tan(x) + cot(2x)"
    assert ai_module._tool_expression(r"\sin^2 x") == "sin(x)^2"


def test_the_backend_solves_inequalities_before_asking_the_model():
    cases = {
        "Решите неравенство 6^(2x) <= 1/36\n6^(2x) <= 6^(-2)\nx <= -1": "x <= -1",
        r"Решите неравенство: \left(\frac{1}{3}\right)^{5-3x} \leqslant 81": "x <= 3",
        r"Решите неравенство: 3^{2-x} \geq 9": "x <= 0",
        "Реши неравенство: 5^(x-1) < 25": "x < 3",
        "Решите неравенство x^2 - 5x + 6 > 0": "x < 2",
    }
    for problem, expected in cases.items():
        trace = ai_module._prerun_reference_tool(problem, "algebra")
        assert [item["tool"] for item in trace] == ["math_solve_inequalities"], problem
        assert expected in trace[0]["payload"]["result"]["result"]["text"], (problem, trace[0]["payload"])


def test_an_inequality_check_compares_the_last_line_with_the_solution_set():
    right = "Решите неравенство 6^(2x) <= 1/36\n6^(2x) <= 6^(-2)\n2x <= -2\nx <= -1"
    wrong = "Решите неравенство 6^(2x) <= 1/36\n2x <= -2\nx <= 1"
    half = "Решите неравенство x^2-5x+6>0\n(x-2)(x-3)>0\nx<2"

    def verdict(problem):
        return ai_module._inequality_final_line_verdict(
            problem, "algebra", ai_module._prerun_reference_tool(problem, "algebra")
        )

    assert verdict(right)["correct"] is True
    assert verdict(wrong)["correct"] is False
    assert verdict(wrong)["actual"] == r"x \leq 1"
    assert verdict(half)["correct"] is False
    # Only the task, no work below it: nothing to compare.
    assert verdict("Решите неравенство 6^(2x) <= 1/36") is None


def _linear(problem, locale="ru"):
    return [step["text"] for step in ai_module._linear_equation_board_steps(problem, locale)]


def test_a_linear_equation_is_worked_out_step_by_step():
    assert _linear("Решите уравнение: 3x - 7 = 2x + 1") == [
        "$$3x - 7 = 2x + 1$$",
        "Перенесём слагаемые с x влево, числа вправо:",
        "$$3 x- 2 x=1+7$$",
        "Приведём подобные слагаемые:",
        "$$x=8$$",
        "Ответ: $$x=8$$",
    ]


def test_a_linear_equation_with_brackets_opens_them_first():
    steps = _linear("Решите уравнение: 2(x - 3) = x + 4")
    assert steps[0] == "$$2(x - 3) = x + 4$$"
    assert steps[1:3] == ["Раскроем скобки:", "$$2 x-6=x+4$$"]
    assert steps[-1] == "Ответ: $$x=10$$"


def test_a_linear_equation_divides_or_multiplies_by_the_coefficient():
    assert "Разделим обе части на (-3):" in _linear("Решите уравнение: -3x + 4 = 10")
    assert _linear("Решите уравнение: -3x + 4 = 10")[-1] == "Ответ: $$x=-2$$"
    halves = _linear("Решите уравнение: x/2 + 1 = 4")
    assert "Умножим обе части на 2:" in halves
    assert "$$x=3\\cdot2=6$$" in halves
    thirds = _linear("Решите уравнение: -x/3 = 2")
    assert "Умножим обе части на (-3):" in thirds
    assert thirds[-1] == "Ответ: $$x=-6$$"
    assert _linear("Solve: x/2 + 1 = 4", "en")[-1] == "Answer: $$x=6$$"


def test_only_linear_equations_are_worked_out_by_the_backend():
    for problem in (
        "Решите уравнение: x^2 - 5x + 6 = 0",
        "Решите уравнение: 2x + 1 = 2x + 1",
        "Решите уравнение: sqrt(x + 1) = 3",
        "Решите неравенство: 2x + 1 > 3",
    ):
        assert ai_module._linear_equation_board_steps(problem, "ru") is None, problem


def test_the_board_gets_the_linear_working_without_asking_the_model(monkeypatch):
    def no_model(**_):
        raise AssertionError("the model must not be asked")

    monkeypatch.setattr(ai_module, "OpenAI", no_model)
    monkeypatch.setattr(ai_module, "get_openai_key", lambda: None)
    monkeypatch.setattr(ai_module.settings, "ai_base_url", "http://localhost:11434/v1")
    text, steps, _actions = ai_module.generate_board_response(
        "solution", "Решите уравнение: 3x - 7 = 2x + 1", subject="algebra", include_actions=True
    )
    assert steps[-1] == {"text": "Ответ: $$x=8$$", "kind": "result"}
    assert "3 x- 2 x=1+7" in text
