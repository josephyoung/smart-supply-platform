"""Exercise the pinned Pi CLI and extensions with a loopback-only model transport."""

import json
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.agents import pi, runtime


def test_first_response_transport_recovery_preserves_review_and_deadline(monkeypatch):
    calls = []

    def invoke(skill, context, budget, review_only):
        calls.append((skill, context, budget, review_only))
        if len(calls) == 1:
            raise pi.ResearchError("provider_error")
        return pi.Report({"decisions": []})

    monkeypatch.setenv("PI_CORRECTIONS", "1")
    monkeypatch.setattr(pi, "_invoke", invoke)
    request = {"records": ["original"]}
    report = pi.run("review", request, 25, review_only=True)
    assert report.payload == {"decisions": []}
    assert len(calls) == 2 and calls[0] == ("review", request, 25, True)
    assert calls[1][0:2] == calls[0][0:2] and 0 < calls[1][2] <= 25 and calls[1][3]


@pytest.mark.parametrize(
    ("error", "trace", "enabled"),
    [
        ("rate_limited", [], "1"),
        ("provider_error", [{"tool": "read_pages"}], "1"),
        ("provider_error", [], "0"),
    ],
)
def test_transport_does_not_replay_rate_limits_or_tool_calls(monkeypatch, error, trace, enabled):
    calls = []

    def invoke(*args):
        calls.append(args)
        raise pi.ResearchError(error, trace)

    monkeypatch.setenv("PI_CORRECTIONS", enabled)
    monkeypatch.setattr(pi, "_invoke", invoke)
    with pytest.raises(pi.ResearchError, match=error):
        pi.run("test", {})
    assert len(calls) == 1


def test_reference_notes_are_part_of_the_next_skill_snapshot(tmp_path, monkeypatch):
    root = tmp_path / "skills"
    folder = root / "any-skill"
    notes = folder / "references"
    notes.mkdir(parents=True)
    (root / "search").mkdir()
    (root / "search" / "SKILL.md").write_text("tools", encoding="utf8")
    (folder / "SKILL.md").write_text("[Index](https://example.org/index)", encoding="utf8")
    path = notes / "new.md"
    monkeypatch.setattr(runtime, "SKILLS", root)

    def environment(work, *, skill):
        (work / "web-search.json").write_text("{}", encoding="utf8")
        return "fixture", {}

    monkeypatch.setattr(runtime, "environment", environment)
    snapshots = []
    for suffix in ("old", "current"):
        path.write_text(f"参考门户 [{suffix}](https://example.org/{suffix})", encoding="utf8")
        work = tmp_path / suffix
        work.mkdir()
        profile = runtime.profile(work, "any-skill")
        snapshots.append(profile)
        links = json.loads((work / "page-refs.json").read_text(encoding="utf8"))
        assert links == {"s1": "https://example.org/index", "s2": f"https://example.org/{suffix}"}
    assert snapshots[0].revision != snapshots[1].revision
    assert "old" in snapshots[0].skill_path.read_text(encoding="utf8")
    assert "current" in snapshots[1].skill_path.read_text(encoding="utf8")


def test_short_link_ids_follow_skill_content_without_matching_products():
    url = "https://brand.example/store/id?v=1&area=example"
    rendered, refs = runtime.link_references(
        f"[Example]({url}), [Again]({url}) and [next](https://more.example/)"
    )
    assert refs == {"s1": url, "s2": "https://more.example/"}
    assert "[s1] Example (brand.example)" in rendered and "[s1] Again" in rendered
    assert "[s2] next" in rendered
    assert runtime.link_references("No links, only a new model.") == ("No links, only a new model.", {})


@pytest.mark.skipif(
    not pi.WEB_ACCESS.is_file() or not shutil.which("node"), reason="install pi-runtime dependencies"
)
def test_skill_and_tools_loaded_once_per_task(tmp_path, monkeypatch):
    requests = []

    class Model(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            delta = {"role": "assistant", "content": '{"received":true}'}
            stop_reason = "stop"
            if len(requests) == 2 or len(requests) == 5:
                # A real local Pi CLI must end after final submission without
                # asking the provider to summarize the entire session again.
                delta = {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": "fixture-1",
                            "type": "function",
                            "function": {
                                "name": "submit_result" if len(requests) == 2 else "read_context",
                                "arguments": '{"received":true,"final":true}'
                                if len(requests) == 2
                                else '{"resource":"history","find":"item-42"}',
                            },
                        }
                    ],
                }
                stop_reason = "tool_calls"
            for chunk, stop in ((delta, None), ({}, stop_reason)):
                packet = {
                    "id": "test",
                    "object": "chat.completion.chunk",
                    "model": "fixture",
                    "choices": [{"index": 0, "delta": chunk, "finish_reason": stop}],
                }
                self.wfile.write(("data: " + json.dumps(packet) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")

    root = tmp_path / "skills"
    shutil.copytree(runtime.SKILLS / "search", root / "search")
    folder = root / "new-skill"
    folder.mkdir()
    reviewer = folder / "review"
    reviewer.mkdir()
    (reviewer / "SKILL.md").write_text(
        "---\nname: review\ndescription: read only\n---\nmarker-789\n", encoding="utf8"
    )
    monkeypatch.setattr(runtime, "SKILLS", root)

    def install(marker):
        (folder / "SKILL.md").write_text(
            f"---\nname: new-skill\ndescription: Test\n---\n{marker}\n", encoding="utf8"
        )

    with ThreadingHTTPServer(("127.0.0.1", 0), Model) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        for k, v in {
            "PI_API": "openai-completions",
            "PI_MODEL": "fixture",
            "PI_API_KEY": "local-test",
            "PI_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
            "PI_WEB_PROXY": "direct",
            "NO_PROXY": "127.0.0.1,localhost",
        }.items():
            monkeypatch.setenv(k, v)

        def ask(**params):
            report = pi.run(
                "new-skill", {**params, "response_schema": {"type": "object", "properties": {}}}, 20
            )
            assert report.payload == {"received": True}
            names = {d["function"]["name"] for d in requests[-1]["tools"]}
            assert names == set(pi.WEB_TOOLS) | {"submit_result"}
            assert not ({"bash", "read", "write", "edit"} & names)
            return report.skill_revision, json.dumps(requests[-1]["messages"])

        try:
            install("original-skill-014")
            with pi.session() as current:
                first, body = ask(product={"name": "unique-product-42"})
                assert "original-skill-014" in body
                assert "SUPPLY_SKILL_FEEDBACK" not in current.profile.env
                (reviewer / "SKILL.md").write_text(
                    "---\nname: review\ndescription: read only\n---\nmarker-790\n", encoding="utf8"
                )
                review = pi.review(
                    {
                        "records": ["fresh-packet"],
                        "response_schema": {
                            "type": "object",
                            "properties": {"received": {"type": "boolean"}},
                        },
                    }
                )
                assert len(requests) == 2
                assert review.submissions == [{"received": True}]
                message = json.dumps(requests[-1]["messages"])
                assert "marker-789" in message and "marker-790" not in message
                assert "fresh-packet" in message and "unique-product-42" not in message
                assert {d["function"]["name"] for d in requests[-1]["tools"]} == {"submit_result"}
                (folder / "on-submit.md").write_text("receipt-101", encoding="utf8")
                install("revised-skill-015")
                followup, body = ask(correction={"request": "correction-77"})
                assert "fresh-packet" not in body
                assert (
                    first == followup
                    and "original-skill-014" in body
                    and "revised-skill-015" not in body
                )
                assert "unique-product-42" in body and "correction-77" in body
                assert "SUPPLY_SKILL_FEEDBACK" not in current.profile.env
            with pi.session() as current:
                second, body = ask(product={"name": "changed-product-43"})
                assert current.profile.env["SUPPLY_SKILL_FEEDBACK"] == "receipt-101"
                assert (
                    first != second and "revised-skill-015" in body and "original-skill-014" not in body
                )
                assert "changed-product-43" in body and "unique-product-42" not in body
            with pi.session():
                calls_before = len(requests)
                report = pi.run(
                    "new-skill",
                    {
                        "history": runtime.Attachment(
                            ["https://example.org/item-42", "https://example.org/other-23"]
                        )
                    },
                    20,
                )
                assert len(requests) == calls_before + 2
                before, after = [json.dumps(req["messages"]) for req in requests[-2:]]
                assert "example.org/item-42" not in before and "example.org/item-42" in after
                assert "example.org/other-23" not in after
                assert report.payload == {"received": True}
                assert not report.pages
        finally:
            server.shutdown()
            thread.join()
