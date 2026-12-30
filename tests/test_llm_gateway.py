"""What the gateway sends and accepts. The real model's answers are measured by evaluation/interpreter.py."""
import json

import anthropic
import httpx2
import pytest

from core.natures import NATURES, NOT_SURE
from workers.llm_gateway import CALLS, NotAvailable, accept, claude, interpret, order

TEXT = "Entretien clim bureau"


def reply(*rows):
    return json.dumps({"lines": [{"line": n, "nature": nature, "quote": q} for n, (nature, q) in enumerate(rows, 1)]})


GOOD = reply(("maintenance", "Entretien clim"))


def test_a_good_answer():
    assert accept(GOOD, [TEXT]) == [("maintenance", "Entretien clim")]


@pytest.mark.parametrize("answer", [
    None, "", "maintenance", "[]", "null", "{}", '{"lines": null}', '{"lines": [1]}', '{"lines": []}',
    reply((NOT_SURE, "")), reply((NOT_SURE, "Entretien")),
    reply(("615", "Entretien")),                            # an account, not a nature
    reply(("maintenance", "Réparation")),                   # invented words
    reply(("maintenance", "")), reply(("maintenance", "En")), reply(("maintenance", None)),
    reply(("maintenance", "Entretien"), ("maintenance", "clim")),          # a line that does not exist
    json.dumps({"lines": [{"line": 2, "nature": "maintenance", "quote": "Entretien"}]}),
    GOOD[:-3]])
def test_anything_else_is_not_sure(answer):
    assert accept(answer, [TEXT]) is None


def test_every_line_needs_its_own_answer_and_quote():
    texts = ["Réparation machine", "Joint"]
    assert accept(reply(("maintenance", "Réparation"), ("maintenance", "Joint")), texts)
    assert accept(reply(("maintenance", "Réparation"), ("maintenance", "Réparation")), texts) is None
    assert accept(reply(("maintenance", "Réparation"), (NOT_SURE, "")), texts) is None


def test_the_list_is_shown_in_three_orders():
    orders = [order(n) for n in range(CALLS)]
    assert CALLS == 3 and len({tuple(o) for o in orders}) == 3
    assert all(set(o) == {*NATURES, NOT_SURE} for o in orders)


def test_one_different_answer_out_of_three_means_not_sure():
    for odd in range(CALLS):
        got = interpret([[TEXT]], lambda texts, o: reply(("energy", "clim")) if o == order(odd) else GOOD)
        assert got.lines == [] and len(got.said) == 3
    assert interpret([[TEXT]], lambda texts, o: GOOD).lines == [("maintenance", "Entretien clim")]


def test_both_readings_must_have_the_same_meaning():
    other = "Entretien c1im bureau"
    same = lambda texts, o: reply(("maintenance", "Entretien"))
    assert interpret([[TEXT], [other]], same).lines == [("maintenance", "Entretien")]
    assert interpret([[TEXT], [other]], lambda texts, o: same(texts, o) if texts == [TEXT] else reply((NOT_SURE, ""))).lines == []


def test_numbers_that_can_identify_someone_are_not_sent():
    sent = []
    interpret([["Entretien 98 123 456", "Contrat 1234567A/A/M/000 a.b@exemple.tn", "500 brochures A4"]], lambda texts, o: sent.append(texts))
    assert sent[0] == ["Entretien […]", "Contrat […]/A/M/000 […]", "500 brochures A4"]


def server(answer):
    seen = []

    def handle(request):
        seen.append(json.loads(request.content))
        return answer
    client = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handle))
    return claude.connect("not-a-key", http_client=client, max_retries=0), seen


def message(text, stop="end_turn"):
    return httpx2.Response(200, json={"id": "m", "type": "message", "role": "assistant", "model": claude.MODEL, "stop_reason": stop, "stop_sequence": None,
        "content": [{"type": "text", "text": text}], "usage": {"input_tokens": 1, "output_tokens": 1}})


def test_the_request_holds_the_descriptions_and_nothing_else():
    ask, seen = server(message(GOOD))
    assert ask([TEXT], order(1)) == GOOD
    body = seen[0]
    assert body["messages"] == [{"role": "user", "content": json.dumps([TEXT])}] and "tools" not in body
    row = body["output_config"]["format"]["schema"]["properties"]["lines"]["items"]
    assert row["properties"]["nature"]["enum"] == order(1)
    assert all(n in body["system"] for n in NATURES) and not any(account in body["system"] for account, _ in NATURES.values())


@pytest.mark.parametrize("stop", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_an_unfinished_answer_is_not_read(stop):
    ask, _ = server(message(GOOD, stop))
    assert ask([TEXT], order(0)) is None


@pytest.mark.parametrize("status, error", [(401, NotAvailable), (403, NotAvailable), (400, NotAvailable), (429, anthropic.RateLimitError),
                                           (500, anthropic.InternalServerError)])
def test_errors(status, error):
    ask, _ = server(httpx2.Response(status, json={"type": "error", "error": {"type": "x", "message": "no"}}))
    with pytest.raises(error):
        ask([TEXT], order(0))
