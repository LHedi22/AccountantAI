"""What the gateway sends and accepts. The real model's answers are measured by evaluation/interpreter.py."""
import json
import math
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from core.natures import NATURES, NOT_SURE
from evaluation.interpreter import cases
from workers.llm_gateway import CALLS, NotAvailable, accept, interpret, local, order

TEXT = "Entretien clim bureau"


def reply(*rows, certainty=0.99):
    return json.dumps({"lines": [{"line": n, "nature": nature, "quote": q, "certainty": certainty} for n, (nature, q) in enumerate(rows, 1)]})


GOOD = reply(("maintenance", "Entretien clim"))

SAID = {"lines": [{"line": 1, "quote": "Entretien clim", "nature": "maintenance"}]}      # what the model itself writes


def test_a_good_answer():
    assert accept(GOOD, [TEXT]) == [("maintenance", "Entretien clim")]


@pytest.mark.parametrize("answer", [
    None, "", "maintenance", "[]", "null", "{}", '{"lines": null}', '{"lines": [1]}', '{"lines": []}',
    reply((NOT_SURE, "")), reply((NOT_SURE, "Entretien")),
    reply(("615", "Entretien")),                            # an account, not a nature
    reply(("maintenance", "Réparation")),                   # invented words
    reply(("maintenance", "")), reply(("maintenance", "En")), reply(("maintenance", None)),
    reply(("maintenance", "Entretien"), ("maintenance", "clim")),          # a line that does not exist
    json.dumps({"lines": [{"line": 2, "nature": "maintenance", "quote": "Entretien", "certainty": 0.99}]}),
    json.dumps({"lines": [{"line": 1, "nature": "maintenance", "quote": "Entretien"}]}),      # no certainty given
    reply(("maintenance", "Entretien"), certainty=0.949),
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
        assert got.lines == [] and len(got.said) == max(odd, 1) + 1     # stops at the first disagreement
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


@pytest.fixture
def model(monkeypatch):
    """A stand-in for llama.cpp's server. `reply` is what it answers, `seen` what it received."""
    class Model(BaseHTTPRequestHandler):
        reply, seen = (200, {}), []

        def do_POST(self):
            Model.seen.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            status, body = Model.reply
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *_):
            pass
    server = HTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    monkeypatch.setattr(local, "URL", f"http://127.0.0.1:{server.server_port}")
    yield Model
    server.shutdown()
    server.server_close()


def message(text, stop="stop", logprobs=None):
    """Tokens of 4 bytes, so that some start or end in the middle of a word or of an Arabic letter."""
    raw = text.encode()
    tokens = [{"bytes": list(raw[n:n + 4]), "logprob": (logprobs or {}).get(n // 4, 0.0)} for n in range(0, len(raw), 4)]
    return 200, {"choices": [{"finish_reason": stop, "message": {"role": "assistant", "content": text}, "logprobs": {"content": tokens}}]}


def test_the_request_holds_the_descriptions_and_nothing_else(model):
    model.reply = message(json.dumps(SAID))
    assert json.loads(local.ask([TEXT], order(1))) == {"lines": [{**SAID["lines"][0], "certainty": 1.0}]}
    path, body = model.seen[0]
    system, user = body["messages"]
    assert path == "/v1/chat/completions" and body["temperature"] == 0 and "tools" not in body
    assert user == {"role": "user", "content": json.dumps([TEXT])}
    row = body["response_format"]["json_schema"]["schema"]["properties"]["lines"]["items"]
    assert row["properties"]["nature"]["enum"] == order(1)
    assert all(n in system["content"] for n in NATURES) and not any(account in system["content"] for account, _ in NATURES.values())


def test_the_certainty_is_the_probability_of_the_nature_only(model):
    said = {"lines": [{"line": 1, "quote": 'إصلاح "nature": "rent"', "nature": "maintenance"}, {"line": 2, "quote": "loyer", "nature": "rent"}]}
    text = json.dumps(said, ensure_ascii=False)
    place = text.encode().index(b"maintenance") // 4
    model.reply = message(text, logprobs={0: -5.0, place: math.log(0.9), place + 1: math.log(0.5)})
    assert [row["certainty"] for row in json.loads(local.ask([TEXT, TEXT], order(0)))["lines"]] == [0.45, 1.0]


def test_an_unfinished_answer_is_not_read(model):
    model.reply = message(GOOD, "length")
    assert local.ask([TEXT], order(0)) is None


@pytest.mark.parametrize("status, error", [(400, NotAvailable), (404, NotAvailable), (500, urllib.error.HTTPError), (503, urllib.error.HTTPError)])
def test_errors(model, status, error):
    model.reply = status, {"error": {"message": "no"}}
    with pytest.raises(error):
        local.ask([TEXT], order(0))


@pytest.mark.parametrize("url", ["https://api.example.com", "http://192.168.1.20:8119", "http://127.0.0.1.example.com"])
def test_a_model_on_another_computer_is_refused(monkeypatch, url):
    monkeypatch.setattr(local, "URL", url)
    monkeypatch.setattr(local, "_local", None)          # any request would fail differently
    with pytest.raises(NotAvailable, match="this computer"):
        local.ask([TEXT], order(0))


def test_the_examples_given_to_the_model_are_not_in_the_evaluation():
    tested = {text.casefold() for rows in cases().values() for _, texts in rows for text in texts}
    assert len(tested) > 100 and not [text for text, _, _ in local.EXAMPLES if text.casefold() in tested]
