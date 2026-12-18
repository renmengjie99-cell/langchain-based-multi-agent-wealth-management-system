import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from langchain_openai import ChatOpenAI

from wealth_agent.config import Settings
from wealth_agent.llm import LLMConfigError, make_llm


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        payload = {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 0,
            "model": "test-model",
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "calculate_goal",
                                    "arguments": json.dumps({"x": 1}),
                                },
                            }
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
            ],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class AdapterTests(unittest.TestCase):
    def test_chat_openai_parses_tool_calls(self):
        server = HTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            llm = ChatOpenAI(
                model="test-model",
                base_url=f"http://127.0.0.1:{server.server_port}",
                api_key="test-key",
                max_retries=0,
            )
            response = llm.invoke([{"role": "user", "content": "hello"}])
            self.assertEqual(len(response.tool_calls), 1)
            self.assertEqual(response.tool_calls[0]["name"], "calculate_goal")
            self.assertEqual(response.tool_calls[0]["args"], {"x": 1})
        finally:
            server.shutdown()
            server.server_close()

    def test_make_llm_requires_api_key(self):
        settings = Settings(
            base_url="https://api.deepseek.com",
            api_key="",
            model="deepseek-chat",
            judge_model="deepseek-chat",
            temperature=0.2,
            max_tokens=4096,
            db_path=Path("x.db"),
            checkpoint_path=Path("y.db"),
            fake_model=False,
        )
        with self.assertRaises(LLMConfigError):
            make_llm(settings)


if __name__ == "__main__":
    unittest.main()
