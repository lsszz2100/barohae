"""Settings, quick commands, replies and the local server. Nothing here starts an AI or touches the screen."""

import base64
import http.client
import io
import json
import threading
import time
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from barohae import connections, instant, server
from barohae.cli_ai import Session, child_env, split_messages
from barohae.elements import ITEMS
from barohae.engine.commands import Command, parse_line
from barohae.engine.providers.anthropic import build_payload
from barohae.engine.providers.base import Message
from barohae.engine.config import Config, ConfigError
from barohae.memory import TOTAL_CHARS, Entry, Memory
from barohae.settings import Settings
from barohae.tasks import Reply, Tasks, task_seconds


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("BAROHAE_DATA_DIR", str(tmp_path))
    return Settings()


@pytest.fixture
def app(settings, monkeypatch):
    monkeypatch.setattr(Tasks, "warm", lambda self: None)
    made = server.App(0)
    httpd = server.Server(("127.0.0.1", 0), type("H", (server.Handler,), {"app": made}))
    port = httpd.server_address[1]
    made.hosts = {f"127.0.0.1:{port}"}
    made.port = port
    threading.Thread(target=httpd.serve_forever, args=(0.02,), daemon=True).start()
    yield made
    httpd.shutdown()
    httpd.server_close()


def call(app, method, path, body=None, **headers):
    conn = http.client.HTTPConnection("127.0.0.1", app.port, timeout=10)
    sent = {"Content-Type": "application/json"} if method == "POST" else {}
    sent.update({k.replace("_", "-"): v for k, v in headers.items()})
    conn.request(method, path, json.dumps(body or {}) if method == "POST" else None, sent)
    answer = conn.getresponse()
    data = answer.read()
    conn.close()
    return answer, data


def test_a_key_is_encrypted_on_disk_and_never_shown(settings, tmp_path):
    settings.update("claude", "api", "claude-sonnet-5-6", "secret-value-123")
    settings.save()
    stored = "".join(p.read_text(encoding="utf-8", errors="replace") for p in tmp_path.rglob("*") if p.is_file())
    assert "secret-value-123" not in stored
    assert "secret-value-123" not in json.dumps(settings.public())
    assert settings.public()["ai"]["claude"]["has_key"] is True
    assert Settings().key("claude") == "secret-value-123"
    settings.forget_key("claude")
    assert not Settings().key("claude")


def test_a_damaged_settings_file_starts_fresh(settings, tmp_path):
    settings.save()
    for path in tmp_path.rglob("*.json"):
        path.write_text("{broken", encoding="utf-8")
    assert Settings().active == "claude"


def test_signed_in_programs_do_not_get_api_keys(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    assert not {"ANTHROPIC_API_KEY", "GEMINI_API_KEY"} & set(child_env("claude"))


@pytest.mark.parametrize(
    "text, limit",
    [("메모장 열어줘", 1800), ("40분 동안 정리해줘", 2700), ("2시간 동안 해줘", 7500), ("90시간 해줘", 28800)],
)
def test_long_requests_get_long_limits(text, limit):
    assert task_seconds(text) == limit


@pytest.mark.parametrize(
    "text, field, value",
    [
        ("유튜브 열어줘", "url", "youtube.com"),
        ("네이버에서 날씨 검색해줘", "url", "naver.com"),
        ("메모장 열어줘", "app", "notepad"),
        ("뒤로 가줘", "keys", "alt+left"),
        ("새로고침해줘", "keys", "f5"),
        ("소리 키워줘", "keys", "volumeup"),
    ],
)
def test_simple_requests_need_no_ai(text, field, value):
    _, todo = instant.pick([text], "chrome.exe")
    assert todo and value in getattr(todo, field)


@pytest.mark.parametrize("text", ["메모장 열어서 안녕이라고 써줘", "엄마한테 카톡 보내줘", "이 파일 삭제해줘"])
def test_other_requests_go_to_the_ai(text):
    assert instant.pick([text], "chrome.exe") == (text, None)


def test_a_second_guess_of_the_speech_can_match():
    assert instant.pick(["유투부 여러조", "유튜브 열어줘"], "")[1]


def feed(*lines, error=""):
    reply = Reply()
    for line in lines:
        reply.feed(line, error)
    return reply


def test_reply_prefers_what_the_model_said_last():
    said = feed('[  1.0] say: "안녕하세요"', "[  1.1] result: done after 1 turn(s), 2 command(s): 인사했습니다.")
    assert said.text == "안녕하세요" and said.ended
    later = feed('[  1.0] say: "찾는 중"', "[  2.0] turn 2: frame", "[  3.0] result: done after 2 turn(s), 3 command(s): 열었습니다.")
    assert later.text == "열었습니다."


def test_reply_explains_failures():
    end = "[  9.0] result: error after 1 turn(s), 0 command(s) [ProviderError: x]"
    assert feed(end, error="로그인이 필요합니다.").text == "로그인이 필요합니다."
    assert "끝내지 못했습니다" in feed(end).text
    assert feed("[  9.0] result: stopped after 1 turn(s), 0 command(s)").text == "멈췄습니다."


class FakeWorker:
    def __init__(self):
        self.sent = []
        self.ready = threading.Event()

    def alive(self):
        return True

    def tell(self, message):
        self.sent.append(message)
        return True


@pytest.fixture
def tasks(settings, monkeypatch):
    monkeypatch.setattr(Tasks, "warm", lambda self: None)
    desktop = SimpleNamespace(
        pinned=True, target_display=lambda: 1, focus_target=lambda: True, front_exe=lambda: "", launch=lambda **k: None
    )
    made = Tasks(settings, desktop, "http://127.0.0.1:1/v1")
    made.worker = FakeWorker()
    return made


def test_a_request_during_a_task_joins_it(tasks):
    tasks.start(["보고서 정리해줘"])
    tasks.start(["제목도 바꿔줘"])
    assert [next(iter(m)) for m in tasks.worker.sent] == ["run", "note"]
    tasks._line(tasks.worker, "[note] 제목도 바꿔줘")
    tasks._line(tasks.worker, "[end] 0")
    assert tasks.running is False and len(tasks.worker.sent) == 2


def test_a_request_said_as_the_task_ends_is_not_lost(tasks):
    tasks.start(["보고서 정리해줘"])
    tasks.start(["이제 표를 만들어줘"])
    tasks._line(tasks.worker, "[end] 0")
    deadline = time.monotonic() + 3
    while len(tasks.worker.sent) < 3 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert tasks.worker.sent[2]["run"]["text"] == "이제 표를 만들어줘"


def test_stopping_drops_what_was_queued(tasks):
    tasks.start(["보고서 정리해줘"])
    tasks.start(["이제 표를 만들어줘"])
    tasks.worker.ready.wait = lambda _=None: True
    tasks.stop()
    assert not tasks.running and tasks.reply.text == "멈췄습니다."
    time.sleep(0.05)
    assert "run" not in tasks.worker.sent[-1]


def test_a_reply_cut_off_by_stop_is_not_an_error(tasks):
    tasks.start(["보고서 정리해줘"])

    def end(_=None):
        tasks.fail("프로그램 종료 코드 1", tasks.id)
        tasks._line(tasks.worker, "[  1.0] result: error after 1 turn(s), 0 command(s) [x]")
        tasks._line(tasks.worker, "[end] 1")
        return True

    tasks.worker.ready.wait = end
    tasks.stop()
    assert tasks.reply.text == "멈췄습니다." and not tasks.ai_error


def told(session, memory, system="rules", screen="AAAA"):
    return session.parts(system, [("text", "Task: x"), ("image/jpeg", screen)], memory)


def test_a_session_is_told_everything_once():
    memory, session = Memory(), Session()
    memory.add(Entry("예전 일", [], "끝"))
    first = told(session, memory)
    assert "rules" in first[0][1] and "예전 일" in first[1][1] and first[-1][0] == "image/jpeg"
    memory.add(Entry("이 세션이 한 일", [], "끝", session))
    second = " ".join(text for _, text in told(session, memory))
    assert "rules" not in second and "예전 일" not in second and "이 세션이 한 일" not in second
    memory.add(Entry("즉시 명령", [], "열었습니다"))
    assert "즉시 명령" in " ".join(text for _, text in told(session, memory))
    assert "이 세션이 한 일" in " ".join(text for _, text in told(Session(), memory))


def screenshot(*boxes):
    image = Image.new("RGB", (640, 360), "white")
    for box in boxes:
        ImageDraw.Draw(image).rectangle(box, fill="black")
    out = io.BytesIO()
    image.save(out, "JPEG", quality=70)
    return base64.b64encode(out.getvalue()).decode()


def test_an_unchanged_screen_is_not_sent_again():
    memory, session = Memory(), Session()
    told(session, memory, screen=screenshot())
    assert told(session, memory, screen=screenshot((0, 0, 1, 1)))[-1][0] == "text"
    assert told(session, memory, screen=screenshot((10, 10, 16, 22)))[-1][0] == "image/jpeg"  # one typed letter
    assert told(session, memory, screen=screenshot((10, 10, 16, 22)))[-1][0] == "text"
    assert told(session, memory, screen=screenshot())[-1][0] == "image/jpeg"


def test_only_changes_in_the_item_list_are_sent():
    session = Session()
    items = [f'button "b{i}" {i} 5' for i in range(20)]
    assert session._changed_items("Task: x\n" + ITEMS + "; ".join(items)).endswith("; ".join(items))
    assert session._changed_items(ITEMS + "; ".join(items)) == "Clickable items: as listed before"
    changed = session._changed_items(ITEMS + "; ".join([*items[1:], 'link "new" 9 9']))
    assert 'new: link "new" 9 9' in changed and 'gone: button "b0" 0 5' in changed and "b7" not in changed
    other = ITEMS + "; ".join(f'link "c{i}" {i} 5' for i in range(20))
    assert session._changed_items(other) == other
    full = [session._changed_items(other) == other for _ in range(Session.FULL_LIST_EVERY + 1)]
    assert full[-1] and not any(full[:-1])


def test_other_guesses_of_the_speech_reach_the_ai(tasks):
    tasks.start(["보고서 전리해줘", "보고서 정리해줘", "보고 정리해줘", "넷째"])
    assert tasks.worker.sent[0]["run"]["heard"] == ["보고서 정리해줘", "보고 정리해줘"]


def test_a_look_ahead_is_only_taken_between_tasks(tasks):
    tasks.desktop.target = 7
    tasks.glance()
    assert tasks.worker.sent == [{"glance": 1, "window": 7}]
    tasks.start(["보고서 정리해줘"])
    tasks.glance()
    assert len(tasks.worker.sent) == 2


def test_every_ai_is_told_what_was_done_even_after_a_stop(tasks):
    tasks.start(["보고서 정리해줘"])
    tasks._line(tasks.worker, '[  1.0] cmd 1.1  open "https://example.com/report"')
    tasks.worker.ready.wait = lambda _=None: True
    tasks.stop()
    earlier = tasks.memory.text()
    assert "보고서 정리해줘" in earlier and "example.com/report" in earlier and "멈췄습니다" in earlier
    tasks.settings.update("gpt", "api", "gpt-6-luna", "key-value")
    tasks.settings.active = "gpt"
    tasks.start(["아까 하던 것 이어서 해줘"])
    assert tasks.worker.sent[-1]["run"]["earlier"] == earlier  # the API has no session of its own


def test_memory_keeps_old_tasks_short_and_never_grows_without_end():
    memory = Memory()
    for i in range(120):
        memory.add(Entry(f"작업{i} " + "가" * 300, ["type x" * 50] * 30, "결과 " + "나" * 300))
    text = memory.text()
    assert "작업0 " in text and "작업119 " in text and len(text) < TOTAL_CHARS + 400
    for _ in range(500):
        memory.add(Entry("다" * 300, [], "라" * 300))
    assert len(memory.text()) < TOTAL_CHARS + 1200


def test_an_api_run_needs_a_key(tasks):
    tasks.settings.update("claude", "api", "claude-sonnet-5-6")
    tasks.start(["보고서 정리해줘"])
    assert not tasks.running and "API 키" in tasks.reply.text


def test_other_websites_cannot_use_the_server(app):
    assert call(app, "GET", "/api/status")[0].status == 200
    assert call(app, "GET", "/api/status", Host="evil.example")[0].status == 403
    for origin in ("https://evil.example", "null", f"http://127.0.0.1:{app.port}.evil.example"):
        assert call(app, "POST", "/api/run", {"text": "x"}, Origin=origin)[0].status == 403
    assert call(app, "POST", "/api/stop", Content_Type="text/plain")[0].status == 400


def test_oversized_and_broken_bodies_are_refused(app):
    assert call(app, "POST", "/api/run", Content_Length=str(server.MAX_BODY + 1))[0].status == 400
    conn = http.client.HTTPConnection("127.0.0.1", app.port, timeout=10)
    conn.request("POST", "/api/run", "[1]", {"Content-Type": "application/json"})
    assert conn.getresponse().status == 400
    conn.close()


def test_only_our_runner_may_use_the_signed_in_ai(app):
    app.tasks.ais.ai = SimpleNamespace(
        ask=lambda messages, on_text: on_text("say hi\n") or "say hi\n", ready=lambda: True, close=lambda: None
    )
    assert call(app, "POST", "/v1/chat/completions")[0].status == 401
    assert call(app, "POST", "/v1/chat/completions", Authorization="Bearer x")[0].status == 401
    answer, data = call(app, "POST", "/v1/chat/completions", Authorization=f"Bearer {app.tasks.token}")
    assert answer.status == 200 and b"say hi" in data and data.endswith(b"data: [DONE]\n\n")
    assert app.tasks.token.encode() not in call(app, "GET", "/widget")[1] + call(app, "GET", "/api/settings")[1]


def test_pages_cannot_be_framed_and_paths_are_fixed(app):
    answer, _ = call(app, "GET", "/widget")
    assert "frame-ancestors 'none'" in answer.headers["Content-Security-Policy"]
    assert call(app, "GET", "/../settings.py")[0].status == 404


def test_a_key_is_saved_only_after_it_works(app, monkeypatch):
    monkeypatch.setattr(connections, "check_key", lambda *a: "키가 유효하지 않습니다.")
    body = {"ai": "gemini", "method": "api", "key": "bad"}
    answer, data = call(app, "POST", "/api/connect", body)
    assert answer.status == 400 and "유효하지" in data.decode()
    assert not app.settings.key("gemini") and app.settings.active == "claude"
    monkeypatch.setattr(connections, "check_key", lambda *a: "")
    answer, data = call(app, "POST", "/api/connect", {**body, "key": "good-key"})
    assert answer.status == 200 and b"good-key" not in data
    assert app.settings.key("gemini") == "good-key" and app.settings.active == "gemini"


def test_bad_settings_are_refused(app):
    for body in ({"ai": "other", "method": "cli"}, {"ai": "gpt", "method": "x"}, {"ai": "gpt", "method": "cli", "model": "a b;"}):
        assert call(app, "POST", "/api/connect", body)[0].status == 400


def test_spaces_in_a_search_address_are_encoded():
    command = parse_line('open "https://search.naver.com/search.naver?query=오늘 날씨"')
    assert isinstance(command, Command) and command.args["text"].endswith("오늘%20날씨")
    assert not isinstance(parse_line('open "https://a b.com/"'), Command)
    assert not isinstance(parse_line('open "file:///c:/x"'), Command)


def test_keys_are_only_sent_over_https():
    config = Config(provider="openai:x")
    config.base_urls["openai"] = "http://example.com/v1"
    with pytest.raises(ConfigError):
        config.base_url("openai")
    config.base_urls["openai"] = "http://127.0.0.1:1/v1"
    assert config.base_url("openai")


def test_messages_are_split_for_the_programs():
    assert split_messages([{"role": "system", "content": "rules"}, {"role": "user", "content": "hi"}])


def test_the_fixed_part_of_an_anthropic_request_is_cached():
    payload = build_payload("m", [Message("system", "rules"), Message("user", "hi")], [], 10)
    assert payload["system"][0]["cache_control"] == {"type": "ephemeral"}
