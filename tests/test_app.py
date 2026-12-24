"""Settings, quick commands, replies and the local server. Nothing here starts an AI or touches the screen."""

import asyncio
import base64
import http.client
import io
import json
import re
import shutil
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from barohae import apps, connections, durations, instant, lang, planner, runner, server
from barohae.cli_ai import Session, child_env, cli_error, split_messages
from barohae.durations import lasting, repeating, time_limit
from barohae.elements import ITEMS, ScreenReader
from barohae.engine.act.events import OSEvent
from barohae.engine.brain import Brain
from barohae.engine.commands import Command, parse_line
from barohae.engine.providers.anthropic import build_payload
from barohae.engine.providers.base import Message
from barohae.engine.config import Config, ConfigError
from barohae.memory import TOTAL_CHARS, Entry, Memory
from barohae.settings import Settings
from barohae.pointer import GLIDE_MAX_S, glide_point, glide_time, picture, step_text
from barohae.routines import Routines
from barohae.executor import WidgetExecutor
from barohae.planner import GIVING_UP, WidgetBrain
from barohae.tasks import DONE, Reply, Tasks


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
    sent[server.KEY_HEADER] = app.key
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
    assert time_limit(text) == limit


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
    assert "하지 못했습니다" in feed(end).text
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


def test_nobody_else_on_this_pc_can_use_the_server(app):
    for key in ("", "wrong"):
        assert call(app, "GET", "/api/status", X_Barohae_Key=key)[0].status == 403
        assert call(app, "POST", "/api/run", {"text": "x"}, X_Barohae_Key=key)[0].status == 403
    assert server.local_key() == app.key and app.key.encode() not in call(app, "GET", "/widget")[1]
    assert call(app, "POST", "/api/_ai")[0].status == 404


def test_other_websites_cannot_use_the_server(app):
    assert call(app, "GET", "/api/status")[0].status == 200
    assert call(app, "GET", "/api/status", Host="evil.example")[0].status == 403
    for origin in ("https://evil.example", "null", f"http://127.0.0.1:{app.port}.evil.example"):
        assert call(app, "POST", "/api/run", {"text": "x"}, Origin=origin)[0].status == 403
    assert call(app, "POST", "/api/stop", Content_Type="text/plain")[0].status == 400


def test_oversized_and_broken_bodies_are_refused(app):
    assert call(app, "POST", "/api/run", Content_Length=str(server.MAX_BODY + 1))[0].status == 400
    conn = http.client.HTTPConnection("127.0.0.1", app.port, timeout=10)
    conn.request("POST", "/api/run", "[1]", {"Content-Type": "application/json", server.KEY_HEADER: app.key})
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


@pytest.mark.parametrize(
    "text, seconds",
    [
        ("유튜브 영상 30초 이상 틀어놔", 30),
        ("이 화면을 10분 동안 스크롤해줘", 600),
        ("한 시간 반 동안 새로고침해줘", 5400),
        ("삼십초만 기다렸다가 닫아줘", 30),
        ("1분 30초 동안 클릭해줘", 90),
        ("십오 분 넘게 계속해줘", 900),
        ("10초 간격으로 5분 동안 눌러줘", 300),
        ("5분 정도 계속 내려줘", 300),
        ("5분 뒤에 알려줘", 0),
        ("5분 이상 된 파일 정리해줘", 0),
        ("10분짜리 영상 찾아줘", 0),
        ("이분한테 답장해줘", 0),
    ],
)
def test_how_long_a_request_must_go_on(text, seconds):
    assert lasting(text) == seconds


def test_repeated_work_is_recognised():
    assert repeating("이 버튼 열 번 눌러줘") and repeating("계속 새로고침해줘") and repeating("3회 반복해줘")
    assert not repeating("두 번째 영상 틀어줘") and not repeating("네이버 열어줘")


@pytest.mark.parametrize(
    "said, name, task",
    [
        ("메일 열고 새 메일 확인하는 거 아침 루틴으로 등록해줘", "아침", "메일 열고 새 메일 확인하는 거"),
        ("방금 한 거 뉴스 루틴으로 저장해줘", "뉴스", "네이버 뉴스 열고 제목 읽어줘"),
        ("이거 반복 작업으로 등록해줘", "네이버 뉴스 열고 제목 읽어줘", "네이버 뉴스 열고 제목 읽어줘"),
        ("마감 루틴 등록해줘: 엑셀 저장하고 닫기", "마감", "엑셀 저장하고 닫기"),
    ],
)
def test_a_routine_is_registered_when_asked(settings, said, name, task):
    answer = Routines().handle(said, "네이버 뉴스 열고 제목 읽어줘")
    assert "등록했습니다" in answer.text and not answer.task
    assert Routines().all == {name[:16].strip(): task}  # kept on disk


def test_routines_run_list_and_go(settings):
    routines = Routines()
    routines.handle("메일 열고 확인하는 거 아침 루틴으로 등록해줘")
    routines.handle("보고서 저장하는 거 마감 루틴으로 등록해줘")
    for said in ("아침 루틴 실행해줘", "아침 루틴 해줘", "아침 루틴 10분 동안 진행해줘"):
        answer = routines.handle(said)
        assert answer.task.startswith("메일 열고 확인하는") and said in answer.task
    assert "아침, 마감" in routines.handle("루틴 목록 보여줘").text
    assert "아침, 마감" in routines.handle("저녁식사 루틴 실행해줘").text
    assert "지웠습니다" in routines.handle("마감 루틴 삭제해줘").text
    assert list(Routines().all) == ["아침"]


@pytest.mark.parametrize("text", ["네이버 열어줘", "이 버튼 열 번 반복해서 눌러줘", "운동 루틴 추천 영상 찾아줘", "매일 뉴스 읽어줘"])
def test_ordinary_requests_are_never_registered(settings, text):
    routines = Routines()
    assert routines.handle(text) is None and not routines.all and not routines.about(text)


def test_a_routine_goes_to_the_ai_with_its_steps(tasks):
    tasks.start(["뉴스 사이트 돌면서 제목 정리해줘"])
    tasks.running = False
    tasks._remember()
    tasks.start(["방금 한 거 뉴스 루틴으로 등록해줘"])
    assert "등록했습니다" in tasks.reply.text and len(tasks.worker.sent) == 1
    tasks.start(["뉴스 루틴 20분 동안 실행해줘"])
    job = tasks.worker.sent[-1]["run"]
    assert job["text"].startswith("뉴스 사이트 돌면서 제목 정리해줘") and lasting(job["text"]) == 1200


def test_a_draft_does_nothing_until_the_user_has_finished(tasks, monkeypatch):
    monkeypatch.setattr(tasks, "ready", lambda: True)
    number = tasks.draft("보고서 정리해줘")
    assert tasks.worker.sent[-1]["run"]["held"] is True and not tasks.status()["running"]
    assert tasks.start(["보고서 정리해 줘"]) == number
    assert tasks.worker.sent[-1] == {"go": True} and tasks.status()["running"]
    assert not tasks.memory.entries


def test_a_draft_is_dropped_when_the_user_goes_on(tasks, monkeypatch):
    monkeypatch.setattr(tasks, "ready", lambda: True)
    tasks.draft("보고서 정리해줘")
    tasks.worker.ready = SimpleNamespace(clear=lambda: None, wait=lambda s: True)
    tasks.start(["보고서 정리해줘 그리고 저장해줘"])
    sent = tasks.worker.sent
    assert {"stop": True} in sent and {"go": True} not in sent
    assert sent[-1]["run"]["text"].endswith("저장해줘") and not sent[-1]["run"]["held"]
    assert not tasks.memory.entries


def test_quick_commands_and_notes_are_not_drafted(tasks, monkeypatch):
    monkeypatch.setattr(tasks, "ready", lambda: True)
    assert tasks.draft("루틴 목록 보여줘") == 0
    tasks.start(["보고서 정리해줘"])
    assert tasks.draft("제목도 바꿔줘") == 0 and len(tasks.worker.sent) == 1


def test_a_task_that_failed_is_told_to_the_ai_again(tasks):
    session = Session()
    tasks.ais.ai = SimpleNamespace(session=lambda: session, close=lambda: None, tidy=lambda: None)
    for status, by in (("done", session), ("error", None), ("stopped", None)):
        tasks.start(["보고서 정리해줘"])
        tasks.reply.feed(f"[ 1.0] result: {status} after 1 turn(s), 0 command(s)")
        tasks.running = False
        tasks._remember()
        assert tasks.memory.entries[-1].by is by
    tasks.ais.ai = None


def test_the_user_never_sees_technical_errors(settings, tmp_path):
    reply = Reply()
    reply.feed("[  1.000] result: error after 0 turn(s), 0 command(s) [COMError: (-2147220991, 'x')]")
    assert "COMError" not in reply.text and "다시 말씀해" in reply.text
    assert "COMError" in (tmp_path / "errors.log").read_text(encoding="utf-8")
    reply.feed("[  1.000] result: stuck after 3 turn(s), 4 command(s) [skipped a third attempt]")
    assert "할 수 없었습니다" in reply.text


def test_an_app_that_cannot_be_read_does_not_end_the_task():
    class ComError(Exception):
        pass

    class Api:
        def ElementFromHandle(self, hwnd):
            raise ComError("no subscribers")

    reader = ScreenReader()
    reader.thread.submit(lambda: None).result()
    reader.api = Api()
    assert reader._read(1) == []


def test_installed_apps_open_by_name(settings, tmp_path):
    listed = [["Google Chrome", "Chrome"], ["Python 3.12 (64-bit)", "py"], ["카카오톡", "kakao"], ["Uninstall Node.js", "un"]]
    (tmp_path / "apps.json").write_text(json.dumps(listed), encoding="utf-8")
    assert apps.find("크롬") == "shell:AppsFolder\\Chrome" and apps.find("카톡") == "shell:AppsFolder\\kakao"
    assert apps.find("다운로드 폴더") == "shell:Downloads"
    assert not apps.find("Uninstall Node.js") and not apps.find("없는앱")
    assert instant.match("카카오톡 열어줘").app.endswith("kakao")
    assert instant.match("그 파일 열어줘") is None


def test_the_microphone_waits_for_the_end_of_the_sentence():
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    page = (server.UI / "widget.html").read_text(encoding="utf-8")
    words = page[page.index("const norm =") : page.index("const NAMES = {")]
    code = page.partition("/* turn-taking */")[2].partition("/* end turn-taking */")[0]
    script = words + "\n" + code + """
let now = 0, jobs = [], n = 0;
globalThis.setTimeout = (f, ms) => { jobs.push({ at: now + ms, f, id: ++n }); return n; };
globalThis.clearTimeout = (id) => { jobs = jobs.filter((j) => j.id !== id); };
const until = (t) => { for (;;) { jobs.sort((a, b) => a.at - b.at); if (!jobs[0] || jobs[0].at > t) break; const j = jobs.shift(); now = j.at; j.f(); } now = t; };
const play = (said) => {
  now = 0; jobs = []; const log = [];
  const turn = new Turn({ asked: () => false, show() {}, think: (t) => log.push([now, 'think', t]), forget: () => log.push([now, 'forget']), step: (t) => log.push([now, 'step', t]), submit: (t) => log.push([now, 'submit', t]) });
  for (const [at, id, text] of said) { until(at); turn.hear(id, text, []); }
  until(60000); return log;
};
console.log(JSON.stringify([
  play([[0, 'a', '유튜브 열어줘']]),
  play([[0, 'a', '네이버 열어줘'], [1000, 'b', '그리고 날씨도 검색해줘']]),
  play([[0, 'a', '메모장을 열고'], [2800, 'b', '안녕이라고 써줘']]),
  play([[0, 'a', '멈춰']]),
  play([[0, 'a', '유튜브 열어줘'], [900, 'a', '유튜브 열어줘'], [4000, 'a', '유튜브 열어 줘.']]),
  play([[0, 'a', '유튜브 열어줘'], [4000, 'a', '유튜브 열어줘 소리도 키워줘']]),
  play([[0, 'a', '구글 탭을'], [300, 'a', '구글 탭을 열고'], [600, 'a', '구글 탭을 열고 네이버에'], [900, 'a', '구글 탭을 열고 네이버에 접속해']]),
  play([[0, 'a', '세 시간 뒤에 알려줘']]),
  play([[0, 'a', '카톡 보내고 창 닫아줘']]),
  play([[0, 'a', '크롬 열고 싶어']]),
  play([[0, 'a', '네이버 접속해'], [3000, 'a', '네이버 접속해 줘']]),
]));
"""
    done = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    simple, goes_on, pause, stop, revised, more, steps, later, careful, wish, tail = json.loads(done.stdout)
    assert simple == [[450, "think", "유튜브 열어줘"], [1200, "submit", "유튜브 열어줘"]]
    assert [e[1] for e in goes_on] == ["think", "forget", "think", "submit"]
    assert goes_on[-1] == [2200, "submit", "네이버 열어줘 그리고 날씨도 검색해줘"]
    assert pause[0] == [450, "step", "메모장을 열고"] and pause[-1][1:] == ["submit", "안녕이라고 써줘"]
    assert steps[0] == [600, "step", "구글 탭을 열고"] and steps[-1] == [2100, "submit", "네이버에 접속해"]
    assert not any(e[1] == "step" for e in later + careful + wish)
    assert [e[2] for e in tail if e[1] == "submit"] == ["네이버 접속해"]
    assert stop[0][0] <= 150
    assert [e[1] for e in revised] == ["think", "submit"]
    assert [e[2] for e in more if e[1] == "submit"] == ["유튜브 열어줘", "소리도 키워줘"]


def test_a_timed_task_cannot_end_early():
    brain = WidgetBrain.__new__(WidgetBrain)
    brain.cfg = SimpleNamespace(dry_run=False, early_done_threshold=0.8, max_seconds=1800)
    brain.executor, brain.feedback = SimpleNamespace(max_wait=600), []
    brain.plan_time("이 화면을 30초 이상 내려줘")
    brain.began = time.monotonic() - 10
    brain._done_summary = "끝"
    brain._too_early()
    assert brain._done_summary is None and "30 s" in brain.feedback[0] and brain.executor.max_wait == 10000
    brain._done_summary = "할 수 없습니다: 화면이 없습니다"
    brain._too_early()
    assert brain._done_summary
    brain.began, brain._done_summary = time.monotonic() - 31, "끝"
    brain._too_early()
    assert brain._done_summary == "끝"


def test_a_used_up_limit_is_explained_in_korean():
    text = cli_error("You've hit your 5-hour limit · resets 2am (Asia/Seoul)")
    assert "한도" in text and "2am" in text and "hit your" not in text


@pytest.mark.parametrize(
    "text, gives_up",
    [
        ("할 수 없습니다: 폴더를 파악할 수 없습니다", True),
        ("폴더가 아직 열리지 않았습니다", True),
        ("파일을 찾지 못했습니다", True),
        ("화면이 안 보여요", True),
        ("다운로드 폴더를 열었습니다", False),
        ("제목은 12월 보고서입니다", False),
    ],
)
def test_failure_is_recognised_in_what_the_ai_says(text, gives_up):
    assert bool(GIVING_UP.search(text)) is gives_up


def test_failure_is_only_said_after_more_looks_and_other_ways(monkeypatch):
    said = []

    async def engine_dispatch(self, cmd, *rest):
        said.append(cmd.args.get("text", cmd.verb))

    async def engine_turn(self, turn):
        self._done_summary = None
        for line in script[turn]:
            await self._dispatch(parse_line(line), None, None)

    monkeypatch.setattr(Brain, "_dispatch", engine_dispatch)
    monkeypatch.setattr(Brain, "_turn", engine_turn)
    monkeypatch.setattr(planner, "LOOK_AGAIN_S", (0.2, 0.2))
    failed = ['say "폴더를 파악할 수 없습니다"', 'done "할 수 없습니다"']
    script = [['open "다운로드"'], failed, failed, failed, ["press win"], failed, failed, failed, failed]
    brain = WidgetBrain.__new__(WidgetBrain)
    brain.cfg = SimpleNamespace(dry_run=False)
    brain.ring = SimpleNamespace(newest=lambda: None, changes=0)
    brain.feedback, brain._turn_verbs, brain._done_summary, brain.did = [], set(), None, []
    brain._hold, brain.executor = None, SimpleNamespace(show=lambda step: None)

    async def play():
        for turn in range(3):
            await brain._turn(turn)
        assert said == ["다운로드"] and len(brain.feedback) == 2 and "3 of 3" in brain.feedback[1]
        await brain._turn(3)
        assert "another way" in brain.feedback[2] and len(said) == 1
        for turn in range(4, 8):
            await brain._turn(turn)
        assert said == ["다운로드", "press"] and "another way" in brain.feedback[-1]
        await brain._turn(8)

    asyncio.run(play())
    assert said[2:] == ["폴더를 파악할 수 없습니다", "할 수 없습니다"]


def test_a_quick_open_counts_as_still_opening(tasks):
    tasks.start(["보고서 정리해줘"])
    assert tasks.worker.sent[-1]["run"]["opening"] is False
    tasks.running = False
    tasks._instant(instant.Instant("열었습니다.", app="shell:Downloads"))
    tasks.start(["첫 번째 파일 이름 알려줘"])
    assert tasks.worker.sent[-1]["run"]["opening"] is True


def test_the_mouse_glides_and_ends_on_the_target():
    start, end = (0.0, 0.0), (900.0, 500.0)
    path = [glide_point(start, end, i / 20) for i in range(21)]
    assert path[0] == start and path[-1] == end
    assert all(b[0] >= a[0] for a, b in zip(path, path[1:], strict=False))
    assert glide_time(2) == 0 and glide_time(300) < glide_time(900) <= GLIDE_MAX_S == glide_time(9000)


def test_steps_are_named_without_showing_typed_text():
    assert step_text("click", {"x": 1, "y": 2}, "저장") == "클릭: 저장"
    assert step_text("open", {"text": "https://www.naver.com/a?b=c"}) == "여는 중: www.naver.com"
    assert "secret" not in step_text("type", {"text": "secret"})
    assert step_text("say", {"text": "x"}) == ""


def test_the_work_pointer_is_drawn_on_both_sides():
    for flip in (False, True):
        image = picture("클릭: 저장", 0.5, flip)
        assert image.size == (380, 130) and image.getbbox() and image.getpixel((0, 0))[3] < 10


def test_the_widget_shows_the_current_step(tasks):
    tasks.start(["보고서 정리해줘"])
    tasks._line(tasks.worker, "[step] 클릭: 저장")
    assert tasks.status()["step"] == "클릭: 저장"
    tasks._line(tasks.worker, "[end] 0")
    assert tasks.status()["step"] == ""


def focus_run(last, front):
    """What the executor does before a key when `front` is in front and the task works in window 1."""
    calls = []
    executor = WidgetExecutor.__new__(WidgetExecutor)
    executor.desktop = SimpleNamespace(front=lambda: (front, ""), keep_front=lambda hwnd: calls.append(hwnd) or front != hwnd)
    executor.window, executor.last = 1, last
    asyncio.run(executor.hold_focus())
    return calls, executor.window


def test_a_window_that_pops_up_does_not_get_the_keys():
    assert focus_run(("type", time.monotonic()), 2) == ([1], 1)
    assert focus_run(("open", time.monotonic()), 2) == ([], 2)  # the task opened it
    assert focus_run(("open", time.monotonic() - 60), 2) == ([1], 1)


def test_a_task_that_breaks_off_is_taken_up_again(monkeypatch):
    seen = []
    codes = [runner.AGAIN, runner.AGAIN, 0]
    made = runner.Runner.__new__(runner.Runner)
    made.jobs = asyncio.Queue()

    async def run(job, folder):
        seen.append((job.get("tries", 0), job["held"]))
        return codes[len(seen) - 1]

    async def serve():
        made.jobs.put_nowait({"text": "x", "held": True})
        made.jobs.put_nowait(None)
        await made.serve()

    made.run, made.listen = run, lambda loop: None
    asyncio.run(serve())
    assert seen == [(0, True), (1, False), (2, False)]


def test_what_only_the_user_can_do_is_said_at_once():
    brain = WidgetBrain.__new__(WidgetBrain)
    brain.cfg, brain.acted = SimpleNamespace(dry_run=False), True
    assert not brain._gives_up("할 수 없습니다: 로그인이 필요합니다")
    assert brain._gives_up("할 수 없습니다: 버튼이 보이지 않습니다")


def test_the_api_model_list_holds_only_usable_models(monkeypatch):
    answers = {
        "gpt": {"data": [{"id": "gpt-old", "created": 1}, {"id": "gpt-new", "created": 2}, {"id": "gpt-realtime"}, {"id": "whisper-1"}]},
        "claude": {"data": [{"id": "claude-haiku-5-5", "display_name": "Haiku 5.5"}]},
        "gemini": {
            "models": [
                {"name": "models/gemini-x", "displayName": "X", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-embedding", "supportedGenerationMethods": ["embedContent"]},
            ]
        },
    }
    monkeypatch.setattr(connections, "_ask_vendor", lambda name, key, model: (answers[name], ""))
    assert [m["id"] for m in connections.models("gpt", "api", "k")] == ["gpt-new", "gpt-old"]
    assert connections.models("claude", "api", "k") == [{"id": "claude-haiku-5-5", "name": "Haiku 5.5"}]
    assert connections.models("gemini", "api", "k") == [{"id": "gemini-x", "name": "X"}]


def test_a_bad_key_gives_the_reason_and_is_not_saved(app, monkeypatch):
    monkeypatch.setattr(connections, "_ask_vendor", lambda name, key, model: ({}, "API 키가 유효하지 않습니다."))
    for path in ("/api/models", "/api/connect"):
        answer, data = call(app, "POST", path, {"ai": "gpt", "method": "api", "key": "bad-key-value"})
        assert answer.status == 400 and "유효하지" in json.loads(data)["error"]
    assert not app.settings.public()["ai"]["gpt"]["has_key"]


def test_a_finished_web_sign_in_is_used_at_once(app, monkeypatch):
    signed_in = threading.Event()
    monkeypatch.setattr(connections, "check_cli", lambda name: "" if signed_in.is_set() else "로그인이 필요합니다.")
    monkeypatch.setattr(connections, "login", lambda name: SimpleNamespace(poll=lambda: None))
    monkeypatch.setattr(connections, "kill_tree", lambda window: None)
    monkeypatch.setattr(connections.time, "sleep", lambda s: signed_in.wait(5))
    assert app.login({"ai": "gemini"}) == {"done": False}
    assert app.tasks.status()["login"]["state"] == "waiting" and app.settings.active != "gemini"
    signed_in.set()
    for _ in range(100):
        if app.tasks.status()["login"]["state"] == "ok":
            break
        threading.Event().wait(0.02)
    assert app.tasks.status()["login"]["state"] == "ok"
    assert app.settings.active == "gemini" and app.settings.method("gemini") == "cli"


def gemini_turn(monkeypatch, answers):
    """One Gemini request; `answers` maps a model to the errors it gives before it answers."""
    from barohae.engine.providers import gemini

    asked, waits, told = [], [], []

    async def sse(url, **_):
        model = url.split("/models/")[1].split(":")[0]
        asked.append(model)
        if answers.get(model):
            status, body = answers[model].pop(0)
            error = gemini.ProviderError(f"HTTP {status} from x", status=status)
            error.body = body
            raise error
        yield {"candidates": [{"content": {"parts": [{"text": "done"}]}}]}

    async def sleep(seconds):
        waits.append(seconds)

    async def play():
        provider = gemini.GeminiProvider("gemini-3.1-flash-lite", "k", "https://x")
        provider.notice = told.append
        return "".join([t async for t in provider.stream([])])

    monkeypatch.setattr(gemini, "sse_json", sse)
    monkeypatch.setattr(gemini.asyncio, "sleep", sleep)
    monkeypatch.setattr(gemini, "blocked", {})
    return play, asked, waits, told


def test_a_free_gemini_key_goes_on_with_another_model(monkeypatch):
    minute = '{"quotaId": "PerMinutePerProjectPerModel-FreeTier", "retryDelay": "30s"}'
    play, asked, waits, told = gemini_turn(monkeypatch, {"gemini-3.1-flash-lite": [(429, minute)]})
    assert asyncio.run(play()) == "done"
    assert asked == ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite"] and not waits and told


def test_a_paid_gemini_key_waits_and_keeps_its_model(monkeypatch):
    play, asked, waits, _ = gemini_turn(monkeypatch, {"gemini-3.1-flash-lite": [(429, '{"retryDelay": "7s"}')]})
    assert asyncio.run(play()) == "done"
    assert asked == ["gemini-3.1-flash-lite"] * 2 and 7 < waits[0] < 8


def test_a_used_up_free_day_is_said_plainly(monkeypatch):
    from barohae.engine.providers import gemini

    day = '{"quotaId": "PerDayPerProjectPerModel-FreeTier"}'
    answers = {m: [(404, "") if m == "gemini-3.5-flash-lite" else (429, day)] for m in gemini.FREE_MODELS}
    play, asked, waits, _ = gemini_turn(monkeypatch, answers)
    with pytest.raises(gemini.ProviderError) as error:
        asyncio.run(play())
    assert sorted(asked) == sorted(gemini.FREE_MODELS) and not waits
    assert "한도" in runner.api_error(f"HTTP {error.value.status} from x")


def test_pinning_is_kept_for_the_next_start(app, monkeypatch):
    app.desktop.widget = None
    monkeypatch.setattr(app.desktop, "pin", lambda on: setattr(app.desktop, "pinned", on) or ([5, 6] if on else None))
    call(app, "POST", "/api/window", {"action": "pin", "on": True})
    saved = type(app.settings)(app.settings.path)
    assert app.tasks.status()["pinned"] and saved.pinned and saved.place == [5, 6]
    call(app, "POST", "/api/window", {"action": "pin", "on": False})
    saved = type(app.settings)(app.settings.path)
    assert not app.tasks.status()["pinned"] and not saved.pinned and saved.place is None


def mouse_run(monkeypatch, line, kinds, mouse=(500.0, 400.0)):
    """Where the real mouse goes for one command."""
    posted = []
    executor = WidgetExecutor.__new__(WidgetExecutor)
    executor.backend = SimpleNamespace(post=lambda e: posted.append((e.kind, e.x, e.y)))
    executor.live, executor.killswitch = True, SimpleNamespace(stopped=False)
    executor.user_event_count, executor.held = None, SimpleNamespace(keys=[], button=None)
    executor.desktop = SimpleNamespace(mouse_down=lambda: False)
    monkeypatch.setattr("barohae.executor.WINDOWS", True)
    monkeypatch.setattr("barohae.executor.cursor_position", lambda: posted[-1][1:] if posted else mouse)
    events = [OSEvent(kind, 10.0, 20.0) for kind in kinds]
    result = SimpleNamespace(events=events, command=SimpleNamespace(verb=line), error=None)
    asyncio.run(executor._post_events(result))
    return executor, posted


def test_the_users_mouse_is_put_back_after_a_click(monkeypatch):
    executor, posted = mouse_run(monkeypatch, "click", ("mouse_move", "mouse_down", "mouse_up"))
    assert [p[0] for p in posted] == ["mouse_move", "mouse_down", "mouse_up", "mouse_move"]
    assert posted[-1][1:] == (500.0, 400.0) and executor.home is None


def test_a_hover_keeps_the_mouse_until_the_task_goes_on(monkeypatch):
    executor, posted = mouse_run(monkeypatch, "move", ("mouse_move",))
    assert posted == [("mouse_move", 10.0, 20.0)]
    executor.give_back()
    executor.give_back()
    assert posted[1:] == [("mouse_move", 500.0, 400.0)]


def test_moving_the_mouse_does_not_interrupt_the_work():
    from barohae.engine.act.interrupt import UserInputMonitor

    seen = []
    monitor = UserInputMonitor(SimpleNamespace(on_escape=lambda now: False), lambda kind, *_: seen.append(kind))
    monitor.ignored = frozenset({"mouse_move"})
    monitor.handle("mouse_move", None, False)
    monitor.handle("mouse_down", None, False)
    assert seen == ["mouse_down"]


def test_gemini_does_not_ask_to_sign_in_by_itself(tmp_path, monkeypatch):
    from barohae import cli_ai

    monkeypatch.setattr(cli_ai, "data_dir", lambda: tmp_path)
    config = cli_ai.gemini_home() / ".gemini" / "settings.json"
    assert "oauth-personal" not in config.read_text(encoding="utf-8")
    (config.parent / "oauth_creds.json").write_text("{}")
    cli_ai.gemini_home()
    assert "oauth-personal" in config.read_text(encoding="utf-8")


def test_the_real_executor_goes_on_after_a_click(monkeypatch):
    """The arrow and the engine's last position once had the same name, which broke every step after a click."""
    from barohae.engine.clock import SessionClock

    steps, posted = [], []
    arrow = SimpleNamespace(step=steps.append, glide=lambda end: 0.0, click=lambda: None)
    executor = WidgetExecutor(SimpleNamespace(post=posted.append), SessionClock(), live=True)
    executor.arrow = arrow
    executor.desktop = SimpleNamespace(
        mouse_down=lambda: False, focus_target=lambda: None, keep_front=lambda hwnd: False, front=lambda: (1, "")
    )
    monkeypatch.setattr("barohae.executor.WINDOWS", True)
    monkeypatch.setattr("barohae.executor.cursor_position", lambda: (500.0, 400.0))
    display = runner.pick_display(0) if sys.platform == "win32" else None
    if display is None:
        pytest.skip("needs a Windows display")
    frame = runner.Frame(jpeg=b"", width=1000, height=600, t=0.0, display=display)

    async def play():
        for line in ("click 100 100", "press escape", "double 200 100", "scroll 100 100 0 3", "drag 10 10 50 50", 'type "a"'):
            result = await executor.execute(parse_line(line), frame)
            assert result.error is None, (line, result.error)

    asyncio.run(play())
    assert len(steps) == 6 and executor.pointer is not None
    assert {e.kind for e in posted} >= {"mouse_down", "mouse_up", "key_down", "scroll", "unicode"}


def test_words_for_the_widget_itself():
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    page = (server.UI / "widget.html").read_text(encoding="utf-8")
    code = page[page.index("const norm =") : page.index("\n", page.index("const norm ="))] + "\n"
    code += page[page.index("const OWN_ENDING") : page.index("const ENDING")]
    wanted = {
        "종료해": "quit", "종료해 줘": "quit", "음성 끄고 종료해": "quit", "이제 음성 끄고 종료하라고": "quit", "바로해 꺼 줘": "quit",
        "스스로 종료해": "quit", "음성 꺼": "mic-off", "마이크 좀 꺼 줘": "mic-off", "조용히 해": "voice-off", "말하지 마": "voice-off",
        "크롬 종료해 줘": None, "소리 꺼 줘": None, "컴퓨터 꺼 줘": None, "이 창 닫아 줘": None, "종료 버튼 눌러 줘": None, "유튜브 열어 줘": None,
    }  # fmt: skip
    script = code + f"console.log(JSON.stringify({json.dumps(list(wanted))}.map((t) => own(norm(t)) || null)))"
    done = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    assert dict(zip(wanted, json.loads(done.stdout), strict=True)) == wanted


def test_a_program_that_died_is_started_again_once():
    from barohae.cli_ai import DIED, ask_again

    class Ai:
        def __init__(self, errors):
            self.errors, self.asked = errors, 0

        def ask(self, messages, on_text):
            self.asked += 1
            if self.errors:
                raise RuntimeError(self.errors.pop(0))
            on_text("ok")
            return "ok"

    ai = Ai([DIED + " (1)"])
    assert ask_again(ai, [], lambda t: None) == "ok" and ai.asked == 2
    ai = Ai(["로그인이 필요합니다."])
    with pytest.raises(RuntimeError):
        ask_again(ai, [], lambda t: None)
    assert ai.asked == 1


def test_everyday_words_for_a_browser_and_a_blank_tab():
    for text in ("크롬 하나 열고 빈 탭 하나 열어줘", "크롬 켜서 새 탭 하나 띄워 줘", "구글 크롬 열고 빈 탭 하나 열라고"):
        todo = instant.match(text)
        assert todo and todo.browser == "chrome.exe", text
    assert instant.match("크롬 열고 네이버에서 날씨 검색해줘") is None


def test_using_another_window_does_not_throw_the_answer_away(monkeypatch):
    seen = []
    monkeypatch.setattr(Brain, "interrupt", lambda self, reason, *_: seen.append(reason))
    monkeypatch.setattr(planner, "WINDOWS", True)
    brain = WidgetBrain.__new__(WidgetBrain)
    brain._answering, brain._answered_t, brain._turn_commands = False, 0, 0
    under = [2]
    brain.desktop = SimpleNamespace(pointer_on_widget=lambda: False, under_pointer=lambda: under[0])
    brain.executor = SimpleNamespace(window=1)
    brain.interrupt("user mouse_down")
    brain.interrupt("user key_down")
    assert seen == []
    under[0] = 1
    brain.interrupt("user mouse_down")  # in the window the task works in
    brain._turn_commands = 1
    brain.interrupt("user key_down")
    assert seen == ["user mouse_down", "user key_down"]


@pytest.mark.parametrize(
    "said, order",
    [
        ("구글 탭을 열고", "구글 탭을 열어"),
        ("크롬을 연 다음에", "크롬을 열어"),
        ("뉴스 검색하고", "뉴스 검색해"),
        ("이 창 닫고 그리고", "이 창 닫아"),
        ("보고서 정리해줘", "보고서 정리해줘"),
    ],
)
def test_a_step_becomes_an_order_of_its_own(said, order):
    assert instant.order(said) == order


def test_a_step_runs_at_once_and_the_next_one_joins_it(tasks, monkeypatch):
    monkeypatch.setattr(tasks, "ready", lambda: True)
    monkeypatch.setattr("barohae.tasks.WINDOWS", True)
    done = []
    monkeypatch.setattr(tasks, "_instant", lambda todo: done.append(todo.url))
    assert tasks.draft("구글 탭을 열어") == DONE
    tasks.take_step("네이버 열고")
    assert done == ["https://www.google.com/", "https://www.naver.com/"]
    tasks.take_step("뉴스 검색하고")
    tasks.start(["첫 번째 기사 눌러줘"])
    assert tasks.worker.sent[-2]["run"]["text"].endswith("뉴스 검색해")
    assert tasks.worker.sent[-1] == {"note": "첫 번째 기사 눌러줘"}


def test_what_the_user_adds_does_not_waste_the_answer(monkeypatch):
    stopped = []
    monkeypatch.setattr(WidgetBrain, "interrupt", lambda self, reason, *_: stopped.append(reason))
    brain = WidgetBrain.__new__(WidgetBrain)
    brain.task, brain.feedback = "뉴스 검색해", []
    brain.take_note("첫 번째 기사 눌러줘")
    assert not stopped and planner.NOTED in brain.feedback[0]
    brain.take_note("아니 날씨 말고 뉴스")
    assert stopped == ["needs_replan"]


def test_apps_are_known_by_their_english_names(monkeypatch):
    monkeypatch.setattr(apps, "installed", lambda: {"googlechrome": "Chrome"})
    assert apps.find("chrome") == apps.find("크롬") == "shell:AppsFolder\\Chrome"
    assert apps.find("notepad") == "notepad.exe" and not apps.find("nothing like this")


def test_no_step_said_in_quick_succession_is_lost(tasks):
    tasks.start(["보고서 정리해줘"])
    for step in ("제목 바꿔줘", "표 넣어줘", "저장해줘"):
        tasks.start([step])
    tasks._line(tasks.worker, "[note] 제목 바꿔줘")
    assert tasks.late == ["표 넣어줘", "저장해줘"]
    tasks._line(tasks.worker, "[end] 0")
    until = time.monotonic() + 3
    while len(tasks.worker.sent) < 6 and time.monotonic() < until:
        time.sleep(0.01)
    assert tasks.worker.sent[-2]["run"]["text"].endswith("표 넣어줘")
    assert tasks.worker.sent[-1] == {"note": "저장해줘"}


def test_what_is_said_while_a_task_starts_is_kept_for_it():
    made = runner.Runner.__new__(runner.Runner)
    made.brain, made.notes, made.jobs = None, ["old"], asyncio.Queue()
    made.receive({"run": {}})
    made.receive({"note": "저장해줘"})
    taken = []
    made.brain = SimpleNamespace(take_note=taken.append)
    made.take_notes()
    assert taken == ["저장해줘"] and not made.notes


def test_filling_in_a_form_is_not_taken_for_sending_messages():
    brain = WidgetBrain.__new__(WidgetBrain)
    brain.executor = SimpleNamespace(named={(10, 20): "Pick up at 12:30", (30, 40): "Send"})
    brain.gate, brain._sent = SimpleNamespace(confirmations=False), [(1, ("return", "chat", "hi"))]
    click = lambda x, y: SimpleNamespace(verb="click", args={"x": x, "y": y})  # noqa: E731
    assert not brain._sends(click(10, 20), []) and brain._sends(click(30, 40), [])
    verdict = object()
    assert brain._resend_verdict(click(30, 40), verdict, ("click", "chat", "something else")) is verdict


def test_one_changed_button_is_seen_but_not_our_own_widget():
    from PIL import Image, ImageDraw

    from barohae.engine.capture.gate import ChangeGate

    def screen(*boxes):
        image = Image.new("RGB", (1920, 1080), "white")
        for box in boxes:
            ImageDraw.Draw(image).rectangle(box, fill="black")
        return image

    button, widget, cursor = (300, 500, 400, 530), (800, 10, 1120, 148), (300, 700, 301, 718)
    gate = ChangeGate(ignore=lambda: (800 / 1920, 10 / 1080, 1120 / 1920, 148 / 1080))
    gate.check(screen(), 0.0)
    assert gate.check(screen(cursor), 0.1)[0] is False
    assert gate.check(screen(widget), 0.2)[1] in (True, False) and not gate.touched
    gate.check(screen(), 0.3)
    keep, changed, _ = gate.check(screen(button), 0.4)
    assert keep and not changed and gate.touched


@pytest.mark.parametrize("reacts", [True, False])
def test_a_small_reaction_ends_the_task_without_another_turn(monkeypatch, reacts):
    async def base(self):
        await asyncio.sleep(1)
        self.feedback.append("No visible screen change")
        return True

    monkeypatch.setattr(planner.Brain, "_settle", base)
    brain = WidgetBrain.__new__(WidgetBrain)
    brain._last_dispatch_t, brain.feedback, brain._done_summary = 1.0, [], "done"
    brain.ring = SimpleNamespace(last_touched_t=1.2 if reacts else 0.9)
    began = time.monotonic()
    assert asyncio.run(brain._settle()) is not reacts
    assert (time.monotonic() - began < 0.8) is reacts and bool(brain.feedback) is not reacts


def _play(cases):
    """What the widget does with speech: [[ms, what, text], ...] for each case of [[ms, piece, words], ...]."""
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    page = (server.UI / "widget.html").read_text(encoding="utf-8")
    words = page[page.index("const norm =") : page.index("const NAMES = {")]
    code = page.partition("/* turn-taking */")[2].partition("/* end turn-taking */")[0]
    script = words + code + """
let now = 0, jobs = [], n = 0;
globalThis.setTimeout = (f, ms) => { jobs.push({ at: now + ms, f, id: ++n }); return n; };
globalThis.clearTimeout = (id) => { jobs = jobs.filter((j) => j.id !== id); };
const until = (t) => { for (;;) { jobs.sort((a, b) => a.at - b.at); if (!jobs[0] || jobs[0].at > t) break; const j = jobs.shift(); now = j.at; j.f(); } now = t; };
const play = (said) => {
  now = 0; jobs = []; const log = [];
  const turn = new Turn({ asked: () => false, show() {}, think() {}, forget() {}, step: (t) => log.push([now, 'step', t]), submit: (t) => log.push([now, 'submit', t]) });
  for (const [at, id, text] of said) { until(at); turn.hear(id, text, []); }
  until(60000); return log;
};
console.log(JSON.stringify(CASES.map(play)));
""".replace("CASES", json.dumps(cases))
    done = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_english_speech_is_taken_step_by_step():
    simple, steps, pause, name, food, careful, thinking, typed = _play(
        [
            [[0, "a", "Open YouTube"]],
            [[0, "a", "Open Google"], [300, "a", "Open Google and"], [600, "a", "Open Google and go"], [900, "a", "Open Google and go to Reddit"]],
            [[0, "a", "open notepad and"], [2500, "b", "write hello there"]],
            [[0, "a", "open rock and roll radio"]],
            [[0, "a", "search for bread and"], [1500, "a", "search for bread and butter pudding"]],
            [[0, "a", "send the mail to Alex"]],
            [[0, "a", "can you tell me what is the"], [3000, "a", "can you tell me what is the cheapest one"]],
            [[0, "a", "type salt and press on"]],
        ]
    )
    assert simple == [[1200, "submit", "Open YouTube"]]
    assert steps == [[750, "step", "Open Google"], [2100, "submit", "go to Reddit"]] or steps[0][1:] == ["step", "Open Google"]
    assert steps[-1][1:] == ["submit", "go to Reddit"] and len(steps) == 2
    assert pause == [[450, "step", "open notepad"], [3700, "submit", "write hello there"]]
    assert name == [[1200, "submit", "open rock and roll radio"]]
    assert food == [[2700, "submit", "search for bread and butter pudding"]]
    assert careful == [[2000, "submit", "send the mail to Alex"]]
    assert thinking == [[4200, "submit", "can you tell me what is the cheapest one"]]
    assert [e[1] for e in typed] == ["submit"]


def test_english_words_for_the_widget_itself():
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    page = (server.UI / "widget.html").read_text(encoding="utf-8")
    code = page[page.index("const norm =") : page.index("const ENDING")]
    wanted = {
        "Quit Barohae": "quit", "okay, turn yourself off please": "quit", "Stop listening.": "mic-off", "turn off the microphone": "mic-off",
        "Be quiet": "voice-off", "stop talking please": "voice-off", "talk to me again": "voice-on", "Never mind": "stop", "Stop it!": "stop",
        "go ahead": "yes", "no, don\u2019t": "no", "close the window": None, "turn off the lights": None, "quit Chrome": None,
        "stop the video": None, "yes": None, "send it": None,
    }  # fmt: skip
    code += "const kind = (t) => STOP.test(t) ? 'stop' : own(t) || (YES.test(t) ? 'yes' : NO.test(t) ? 'no' : null);"
    code += f"console.log(JSON.stringify({json.dumps(list(wanted))}.map((t) => kind(norm(t)))))"
    done = subprocess.run([node, "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    assert dict(zip(wanted, json.loads(done.stdout), strict=True)) == wanted


def test_every_text_exists_in_both_languages():
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    page = (server.UI / "widget.html").read_text(encoding="utf-8")
    code = page[page.index("const TEXT = {") : page.index("let lang =")]
    code += "const keys = (o, at = '') => Object.entries(o).flatMap(([k, v]) => typeof v === 'object' ? keys(v, at + k + '.') : [at + k + ':' + typeof v]);"
    code += "console.log(JSON.stringify([keys(TEXT.ko), keys(TEXT.en), JSON.stringify(TEXT.en) + Object.values(TEXT.en).join()]))"
    done = subprocess.run([node, "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    korean, english, texts = json.loads(done.stdout)
    assert korean == english and not re.search("[가-힣]", texts)
    used = set(re.findall(r"T\('(\w+)'", page)) | set(re.findall(r'data-(?:text|title|hint)="(\w+)"', page))
    assert used <= {k.partition(":")[0].partition(".")[0] for k in english}
    page_only = re.sub(r"<script>.*</script>", "", page, flags=re.S).replace("한국어", "")
    assert not re.search("[가-힣]", re.sub(r"/\*.*?\*/|<!--.*?-->", "", page_only, flags=re.S))


@pytest.mark.parametrize(
    "said, front, wanted",
    [
        ("Open YouTube", None, "https://www.youtube.com/"),
        ("can you please go to gmail for me?", None, "https://mail.google.com/"),
        ("open Google Maps in Chrome", None, "https://www.google.com/maps"),
        ("search YouTube for lo-fi beats", None, "https://www.youtube.com/results?search_query=lo-fi+beats"),
        ("search for cheap flights on Google", None, "https://www.google.com/search?q=cheap+flights"),
        ("open Chrome and a new blank tab", None, "https://www.google.com/"),
        ("open a new tab", "chrome.exe", "https://www.google.com/"),
        ("open a new tab", "winword.exe", None),
        ("close this tab", "chrome.exe", "ctrl+w"),
        ("scroll down a bit more", "msedge.exe", "pagedown"),
        ("scroll down", "excel.exe", None),
        ("turn the volume up", None, "volumeup*4"),
        ("turn up the heat", None, None),
        ("minimize the window", None, "minimize"),
        ("open notepad", None, "notepad.exe"),
        ("open my downloads folder", None, "shell:Downloads"),
        ("search google for cats and open the first result", None, None),
        ("google maps", None, None),
        ("open the first link", "chrome.exe", None),
        ("What is on this page?", "chrome.exe", None),
        ("go back to the shop and buy it", "chrome.exe", None),
    ],
)
def test_quick_commands_in_english(monkeypatch, said, front, wanted):
    monkeypatch.setattr(apps, "installed", dict)
    todo = instant.match(said, front)
    assert (todo and (todo.keys or todo.url or todo.app)) == wanted
    if todo:
        assert not re.search("[가-힣]", todo.reply)


@pytest.mark.parametrize(
    "text, seconds",
    [
        ("scroll down for 30 seconds", 30), ("keep scrolling for at least two and", 0), ("play it for an hour and a half", 5400),
        ("watch the screen for at least five minutes", 300), ("scroll for 1 minute and 30 seconds", 90), ("do that ten minutes or more", 600),
        ("half an hour", 0), ("wait for half an hour", 1800), ("remind me in 5 minutes", 0), ("set a timer for 5 minutes", 0),
        ("open the mail from 5 minutes ago", 0),
    ],
)  # fmt: skip
def test_lengths_of_time_in_english(text, seconds):
    assert durations.lasting(text) == seconds


def test_routines_in_english(monkeypatch, tmp_path):
    monkeypatch.setenv("BAROHAE_DATA_DIR", str(tmp_path))
    lang.use("en")
    try:
        r = Routines()
        assert r.handle("open my mail", "x") is None and r.handle("what is a routine check", "x") is None
        assert "morning" in r.handle("Save this as my morning routine.", "open my mail").text and r.all == {"morning": "open my mail"}
        r.handle("create a routine called music: open YouTube and play jazz")
        assert r.all["music"] == "open YouTube and play jazz"
        r.handle("save checking the weather as a routine called weather")
        assert r.all["weather"] == "checking the weather"
        assert r.about("run my morning routine") and r.handle("please run my morning routine again").task.startswith("open my mail")
        assert "music" in r.handle("which routines do I have?").text
        assert "Which routine" in r.handle("start the evening routine").text
        r.handle("delete the music routine")
        assert "music" not in r.all
    finally:
        lang.use("ko")


def test_the_language_is_kept_and_reaches_the_messages(monkeypatch, tmp_path):
    monkeypatch.setattr(lang, "of_windows", lambda: "ko")
    settings = Settings(tmp_path / "s.json")
    assert settings.language == "ko" and lang.t("가", "b") == "가"
    settings.language = "en"
    settings.save()
    try:
        assert Settings(tmp_path / "s.json").language == "en" and lang.t("가", "b") == "b"
        assert "2am" in cli_error("You've hit your 5-hour limit · resets 2am") and not re.search("[가-힣]", cli_error("not logged in"))
    finally:
        lang.use("ko")


@pytest.mark.parametrize(
    "text, gives_up",
    [("I can\u2019t find the folder", True), ("The folder is not open yet", True), ("It failed", True), ("Opened the downloads folder", False)],
)
def test_failure_is_recognised_in_english(text, gives_up):
    assert bool(GIVING_UP.search(text)) is gives_up
