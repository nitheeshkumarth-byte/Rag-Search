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

    def test_provider_cache_telemetry_does_not_change_answer(self):
        calls = []
        for cache in (None, 0, 64):
            payload = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"evidence":[]}'}]}}]}
            if cache is not None:
                payload["usageMetadata"] = {"cachedContentTokenCount": cache}

            def response(request, **kwargs):
                calls.append(json.loads(request.data))
                self.assertEqual(request.get_header("X-goog-api-key"), "test")
                self.assertIn("gemini-3.5-flash-lite:generateContent", request.full_url)
                return BytesIO(json.dumps(payload).encode())

            with patch.dict("os.environ", {"GEMINI_API_KEY": "test"}, clear=True), patch("rag.generate.urlopen", response), patch("rag.generate.LOGGER.debug") as log:
                self.assertEqual(generate_answer("question from cook@example.com", {"record": "evidence"}), '{"evidence":[]}')
                if cache is None:
                    log.assert_not_called()
                else:
                    log.assert_called_once_with("Gemini reported %d cached prompt tokens", cache)
        self.assertEqual(calls, [calls[0]] * 3)
        self.assertIn("[redacted]", calls[0]["contents"][0]["parts"][0]["text"])
        self.assertNotIn("cook@example.com", calls[0]["contents"][0]["parts"][0]["text"])
