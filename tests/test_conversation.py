from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from threading import Event
import unittest
from unittest.mock import patch

from rag.conversation import ConversationStore, ConversationUnavailable, Turn, resolve_followup
from rag.generate import generate_answer


class ConversationTest(unittest.TestCase):
    def test_expiry_bounds_and_eviction(self):
        now = [0]
        store = ConversationStore(clock=lambda: now[0], ttl=10, capacity=2)
        owner = ("browser", "role")
        with store.turn(None, owner) as (first, history):
            for i in range(9):
                history.append(Turn(str(i), ()))
        now[0] = 9
        with store.turn(first, owner) as (_, history):
            self.assertEqual([turn.query for turn in history], list(map(str, range(3, 9))))
        now[0] = 10
        with store.turn(None, owner) as (second, _):
            pass
        with store.turn(None, owner):
            pass
        with self.assertRaises(ConversationUnavailable), store.turn(first, owner):
            pass
        with self.assertRaises(ConversationUnavailable), store.turn(second, ("other", "role")):
            pass
        now[0] = 20
        with self.assertRaises(ConversationUnavailable), store.turn(second, owner):
            pass

    def test_turns_are_serialized(self):
        store = ConversationStore()
        owner = ("browser", "role")
        with store.turn(None, owner) as (conversation_id, _):
            pass
        started = Event()

        def followup():
            started.set()
            with store.turn(conversation_id, owner) as (_, history):
                return history[-1].query

        with ThreadPoolExecutor(max_workers=1) as pool:
            with store.turn(conversation_id, owner) as (_, history):
                pending = pool.submit(followup)
                self.assertTrue(started.wait(2))
                self.assertFalse(pending.done())
                history.append(Turn("first", ()))
            self.assertEqual(pending.result(timeout=2), "first")

    def test_discard_revokes_only_the_owners_conversation(self):
        store = ConversationStore()
        owner = ("browser", "role")
        with store.turn(None, owner) as (conversation_id, _):
            store.discard(conversation_id, ("other", "role"))
        with store.turn(conversation_id, owner):
            store.discard(conversation_id, owner)
            with self.assertRaises(ConversationUnavailable), store.turn(conversation_id, owner):
                pass
        with self.assertRaises(ConversationUnavailable), store.turn(conversation_id, owner):
            pass

    def test_resolve_followup_and_topic_change(self):
        keys = ('["serviceTickets", "ST-1038"]',)
        previous = Turn("Service tickets today", keys)
        self.assertEqual(resolve_followup("Which of those mention refrigerant?", previous), ("mention refrigerant", keys))
        self.assertEqual(resolve_followup("Which of those are vegan?", previous), ("vegan", keys))
        self.assertEqual(resolve_followup("Which of those are vegan?", None)[1], ())
        self.assertEqual(resolve_followup("What about yesterday?", previous), ("service tickets What about yesterday?", None))
        self.assertEqual(resolve_followup("Pending gate passes", previous), ("Pending gate passes", None))

    def test_ollama_receives_redacted_question_and_structured_evidence_schema(self):
        def response(request, **kwargs):
            self.assertEqual(request.full_url, "http://127.0.0.1:11434/api/chat")
            call = json.loads(request.data)
            self.assertEqual(call["model"], "llama3.1:8b")
            self.assertFalse(call["stream"])
            fields = call["format"]["properties"]["evidence"]["items"]["properties"]
            self.assertEqual(fields["id"]["enum"], ["record"])
            user = json.loads(call["messages"][1]["content"])
            self.assertEqual(user["query"], "question from [redacted]")
            self.assertEqual(user["excerpts"], {"record": "evidence"})
            payload = {"done": True, "done_reason": "stop", "message": {"content": '{"evidence":[]}'}}
            return BytesIO(json.dumps(payload).encode())

        with patch.dict("os.environ", {}, clear=True), patch("rag.generate.urlopen", response):
            self.assertEqual(generate_answer("question from cook@example.com", {"record": "evidence"}), '{"evidence":[]}')

    def test_ollama_diagnostics_distinguish_timeout_and_exclude_query_content(self):
        with (patch("rag.generate.urlopen", side_effect=TimeoutError),
              self.assertLogs("rag.generate", level="DEBUG") as recorded):
            with self.assertRaisesRegex(ValueError, "timeout"):
                generate_answer("an internal equipment question", {"record": "internal equipment evidence"})
        self.assertIn("outcome=timeout", recorded.output[0])
        self.assertIn("elapsed_ms=", recorded.output[0])
        self.assertNotIn("internal equipment", recorded.output[0])

    def test_ollama_circuit_stops_repeated_requests_during_cooldown(self):
        with (patch("rag.generate.FAILURES", 0), patch("rag.generate.RETRY_AFTER", 0),
              patch("rag.generate.urlopen", side_effect=TimeoutError) as request):
            for _ in range(3):
                with self.assertRaisesRegex(ValueError, "timeout"):
                    generate_answer("equipment issue", {"record": "workplace evidence"})
            with self.assertRaisesRegex(ValueError, "temporarily unavailable"):
                generate_answer("equipment issue", {"record": "workplace evidence"})
            self.assertEqual(request.call_count, 3)
