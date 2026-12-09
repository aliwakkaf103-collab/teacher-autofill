import httpx
from autofill import telegram


class Resp:
    def __init__(self, data): self.data = data
    def json(self): return self.data


class FakeHttp:
    def __init__(self, script): self.script, self.sent = list(script), []
    def get(self, url, **kw):
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return Resp(step)
    def post(self, url, json=None, **kw):
        self.sent.append(json)
        return Resp({})


class Bot:
    outbox = []
    def __init__(self): self.seen = []
    def handle(self, uid, text):
        if text == "boom": raise ValueError("bad")
        self.seen.append(text); return "re:" + text


def upd(i, text): return {"update_id": i, "message": {"from": {"id": 1}, "chat": {"id": 1}, "text": text}}


def test_connection_reset_does_not_kill_loop_and_loses_nothing(tmp_path):
    reset = httpx.ReadError("connection reset https://api.telegram.org/botSECRET/getUpdates")
    h = FakeHttp([{"result": [upd(10, "a")]}, reset, reset, {"result": [upd(11, "b")]}])
    b, sleeps = Bot(), []
    off = str(tmp_path / "off")
    telegram.run(b, h, "api", "tok", [1], offset_path=off, sleep=sleeps.append, max_polls=4)
    assert b.seen == ["a", "b"] and len(sleeps) == 2 and sleeps[1] > sleeps[0]  # backoff grows
    assert open(off).read() == "12"


def test_offset_survives_restart(tmp_path):
    off = str(tmp_path / "off"); open(off, "w").write("42")
    seen = {}
    class H(FakeHttp):
        def get(self, url, **kw):
            seen["offset"] = kw["params"]["offset"]; return Resp({"result": []})
    telegram.run(Bot(), H([]), "api", "tok", [1], offset_path=off, max_polls=1)
    assert seen["offset"] == 42


def test_poison_update_is_skipped_and_error_log_has_no_token(tmp_path, capsys):
    h = FakeHttp([{"result": [upd(1, "boom"), upd(2, "ok")]}, httpx.ReadError("https://api.telegram.org/botSECRET/x")])
    b = Bot()
    telegram.run(b, h, "api", "tok", [1], offset_path=str(tmp_path / "o"), sleep=lambda s: None, max_polls=2)
    assert b.seen == ["ok"]
    err = capsys.readouterr().err
    assert "SECRET" not in err and "ReadError" in err and "ValueError" in err
