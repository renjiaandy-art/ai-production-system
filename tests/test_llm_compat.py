import os, sys, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'ag'))
from core import llm, roster

OA = {'id': 'oa', 'base_url': 'https://api.openai.com/v1', 'protocol': 'openai', 'key': 'x'}
GW = {'id': 'gw', 'base_url': 'http://gateway.test/v1', 'protocol': 'openai', 'key': 'x'}
MSG = [{'role': 'user', 'content': 'hi'}]


def reply(text='ok', finish='stop'):
    return {'choices': [{'message': {'content': text}, 'finish_reason': finish}], 'usage': {'prompt_tokens': 1, 'completion_tokens': 1}}


class Compat(unittest.TestCase):
    def setUp(self):
        llm._quirk.clear()

    def run_call(self, p, model, answers, **kw):
        sent = []

        def http(url, body, headers, timeout):
            sent.append(body); a = answers[len(sent) - 1]
            if isinstance(a, Exception):
                raise a
            return a
        with mock.patch.object(llm, '_http', http):
            try:
                return llm.call(p, model, MSG, max_tokens=100, **kw)[0], sent
            except llm.LLMError as e:
                return e, sent

    def test_new_openai_model_first_request_is_right(self):
        txt, sent = self.run_call(OA, 'gpt-6.2-sol', [reply()], json_mode=True)
        self.assertEqual((txt, len(sent)), ('ok', 1))
        self.assertNotIn('max_tokens', sent[0]); self.assertNotIn('temperature', sent[0])
        self.assertEqual(sent[0]['max_completion_tokens'], 100 + llm.THINK_ROOM)
        self.assertEqual(sent[0]['response_format'], {'type': 'json_object'})

    def test_old_openai_model_keeps_temperature(self):
        _, sent = self.run_call(OA, 'gpt-4.1-mini', [reply()])
        self.assertEqual(sent[0]['max_completion_tokens'], 100); self.assertEqual(sent[0]['temperature'], 0.2)

    def test_other_platform_unchanged(self):
        _, sent = self.run_call(GW, 'qwen-plus', [reply()])
        self.assertEqual(sent[0]['max_tokens'], 100); self.assertEqual(sent[0]['temperature'], 0.2)

    def test_gateway_learns_and_remembers(self):
        e1 = llm.LLMError("HTTP 400 'max_tokens' is not supported. Use 'max_completion_tokens' instead.")
        e2 = llm.LLMError("HTTP 400 'temperature' does not support 0.2")
        txt, sent = self.run_call(GW, 'gpt-6-luna', [e1, e2, reply()])
        self.assertEqual((txt, len(sent)), ('ok', 3))
        _, sent = self.run_call(GW, 'gpt-6-luna', [reply()])
        self.assertNotIn('temperature', sent[0]); self.assertIn('max_completion_tokens', sent[0])

    def test_json_mode_fallback(self):
        txt, sent = self.run_call(GW, 'm', [llm.LLMError('HTTP 400 bad request'), reply()], json_mode=True)
        self.assertEqual(txt, 'ok'); self.assertNotIn('response_format', sent[1])

    def test_auth_error_not_retried(self):
        e, sent = self.run_call(OA, 'gpt-6-luna', [llm.LLMError('HTTP 401 bad key')], json_mode=True)
        self.assertIsInstance(e, llm.LLMError); self.assertEqual(len(sent), 1)

    def test_network_drop_is_retried(self):
        with mock.patch.object(llm.time, 'sleep'), mock.patch.object(llm, '_forget'):
            txt, sent = self.run_call(OA, 'gpt-6.2-sol', [llm.LLMError('EOF occurred in violation of protocol'), llm.LLMError('HTTP 503 busy'), Background.DONE], effort='high')
            self.assertEqual((txt, len(sent)), ('{"a":1}', 3))
            e, sent = self.run_call(OA, 'gpt-6.2-sol', [llm.LLMError('HTTP 429 insufficient_quota')], effort='high')
        self.assertIsInstance(e, llm.LLMError); self.assertEqual(len(sent), 1)

    def test_empty_answer_is_an_error(self):
        e, _ = self.run_call(OA, 'gpt-6-luna', [reply('', 'length')])
        self.assertIsInstance(e, llm.LLMError)


class Roster(unittest.TestCase):
    def test_openai_list_is_trimmed(self):
        ids = ['gpt-6.2-sol', 'gpt-5.5-2026-04-23', 'gpt-5.5-pro', 'gpt-image-2', 'gpt-6.2-sol-healthcare', 'gpt-live-1', 'gpt-5.3-codex', 'gpt-4.1']
        self.assertEqual(roster._keep_openai(ids), ['gpt-6.2-sol', 'gpt-4.1'])

    def test_new_generation_ranks_above_old(self):
        q = lambda m: roster.guess(m)['quality']
        self.assertGreater(q('gpt-6.3-astra'), q('gpt-6.2-sol')); self.assertGreater(q('gpt-6.2-sol'), q('gpt-4o')); self.assertGreater(q('gpt-6-luna'), q('gpt-4.1-mini'))
        self.assertTrue(roster.guess('gpt-6.2-sol')['vision']); self.assertTrue(roster.guess('gpt-6-luna')['fast'])


class LocalTiers(unittest.TestCase):
    """每台机器可以把读图三档换成自己的模型，免费模型不占花费上限"""
    def test_mapped_model_is_used_and_free(self):
        from unittest import mock
        from core import config, llm, roster
        cfg = dict(config.DEFAULT, tiers={'sol': r'qwen3\.8', 'terra': 'gemma-4'}, providers=[])
        rows = [dict(pid='p', pname='p', model=m, score=1, vision=True) for m in ('gemma-4-26b', 'qwen3.8-27b')]
        used = []
        with mock.patch.object(config, 'load', lambda: dict(cfg, providers=[dict(id='p')])), mock.patch.object(roster, 'assign', lambda c=None: {'reader': rows}), \
                mock.patch.object(roster, '_ranked', lambda r, c: rows), mock.patch.object(roster, 'spent', lambda *a: 0), mock.patch.object(roster, '_usage', lambda *a: None), \
                mock.patch.object(llm, 'available', lambda *a: True), mock.patch.object(llm, 'call', lambda p, m, *a, **k: (used.append(m), ('{}', {}))[1]):
            roster.ask('reader', [], only='sol')
            roster.ask('reader', [], only='terra')
        self.assertEqual(used, ['qwen3.8-27b', 'gemma-4-26b'])

    def test_newest_model_of_a_tier_goes_first(self):
        from unittest import mock
        from core import config, llm, roster
        rows = [dict(pid='p', pname='p', model=m, score=1, vision=True) for m in ('gpt-6-sol', 'gpt-6.2-sol', 'gpt-6.1-terra')]
        used = []
        with mock.patch.object(config, 'load', lambda: dict(config.DEFAULT, providers=[dict(id='p')])), mock.patch.object(roster, 'assign', lambda c=None: {'reader': rows}), \
                mock.patch.object(roster, '_ranked', lambda r, c: rows), mock.patch.object(roster, 'spent', lambda *a: 0), mock.patch.object(roster, '_usage', lambda *a: None), \
                mock.patch.object(llm, 'available', lambda *a: True), mock.patch.object(llm, 'call', lambda p, m, *a, **k: (used.append(m), ('{}', {}))[1]):
            roster.ask('reader', [], only='sol')
        self.assertEqual(used, ['gpt-6.2-sol'])

    def test_free_models(self):
        from core import roster
        self.assertEqual(roster.cost('@cf/qwen/qwen3.8-27b', 1e6, 1e6), 0)
        self.assertGreater(roster.cost('gpt-6.2-sol', 1e6, 0), 0)
        self.assertTrue(roster.guess('@cf/qwen/qwen3.8-27b')['vision'])
        self.assertFalse(roster.guess('@cf/qwen/qwen3-30b-a3b-fp8')['vision'])


class Stream(unittest.TestCase):
    def run_with(self, lines, **p):
        import io
        sent = []

        def opener(req, timeout=0):
            sent.append(__import__('json').loads(req.data))
            return io.BytesIO('\n'.join('data: '+x for x in lines).encode())
        with mock.patch.object(llm, '_open', opener):
            try:
                return llm.call(dict(GW, stream=True, **p), 'm', MSG)[0], sent[0]
            except llm.LLMError as e:
                return e, sent[0]

    def test_pieces_are_joined_and_thinking_can_be_off(self):
        got, body = self.run_with(['{"choices":[{"delta":{"content":"{\\"a\\":"}}]}', '{"choices":[{"delta":{"content":1}}]}', '{"choices":[{"delta":{"content":"}"},"finish_reason":"stop"}]}', '[DONE]'], think=False)
        self.assertEqual(got, '{"a":1}')
        self.assertTrue(body['stream'])
        self.assertFalse(body['chat_template_kwargs']['enable_thinking'])

    def test_cut_off_answer_is_an_error(self):
        with mock.patch.object(llm.time, 'sleep', lambda s: None):
            self.assertIsInstance(self.run_with(['{"choices":[{"delta":{"content":"{"}}]}'])[0], llm.LLMError)
            self.assertIsInstance(self.run_with(['{"choices":[{"delta":{"reasoning_content":"x"},"finish_reason":"length"}]}'])[0], llm.LLMError)


class Queue(unittest.TestCase):
    def test_single_lane_platform_gets_one_request_at_a_time(self):
        import threading, time as t
        now, peak = [0], [0]

        def http(url, body, headers, timeout):
            now[0] += 1; peak[0] = max(peak[0], now[0]); t.sleep(0.02); now[0] -= 1
            return reply()
        for serial, want in (([r'^qwen/'], 1), ([], 4)):
            peak[0] = 0
            with mock.patch.object(llm, '_http', http):
                ts = [threading.Thread(target=lambda: llm.call(dict(GW, serial=serial), 'qwen/x', MSG)) for _ in range(4)]
                [x.start() for x in ts]; [x.join() for x in ts]
            self.assertEqual(peak[0], want) if serial else self.assertGreater(peak[0], 1)


class Background(unittest.TestCase):
    P = dict(id='o', base_url='https://api.openai.com/v1', key='k')
    BODY = dict(messages=[dict(role='system', content='写 JSON'), dict(role='user', content=[dict(type='text', text='看图'), dict(type='image_url', image_url=dict(url='data:x', detail='high'))])],
                max_tokens=100, reasoning_effort='medium', response_format=dict(type='json_object'))
    DONE = dict(id='r1', status='completed', output=[dict(type='reasoning'), dict(type='message', content=[dict(type='output_text', text='{"a":1}')])], usage=dict(input_tokens=7, output_tokens=9))

    def run_(self, replies, timeout=60):
        sent, gone = [], []

        def http(url, body, head, timeout_):
            sent.append((url, body))
            r = replies.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        with mock.patch.object(llm, '_http', http), mock.patch.object(llm, '_forget', lambda u, h, running: gone.append((u, running))), mock.patch.object(llm.time, 'sleep', lambda s: None):
            try:
                out = llm._background(self.P, 'gpt-6.2-sol', self.BODY, 'k', timeout)
            except llm.LLMError as e:
                out = e
        import time as t
        for _ in range(50):
            if gone:
                break
            t.sleep(0.01)
        return out, sent, gone

    def test_lost_connection_while_waiting_does_not_lose_or_resend_the_job(self):
        out, sent, gone = self.run_([dict(id='r1', status='queued'), llm.LLMError('Remote end closed connection without response'), dict(id='r1', status='in_progress'), self.DONE])
        self.assertEqual(out['choices'][0]['message']['content'], '{"a":1}')
        self.assertEqual(out['usage'], dict(prompt_tokens=7, completion_tokens=9))
        self.assertEqual(sum(b is not None for _, b in sent), 1)            # 只提交过一次
        b = sent[0][1]
        self.assertTrue(b['background'])
        self.assertEqual(b['input'][0]['role'], 'developer')
        self.assertEqual(b['input'][1]['content'][1], dict(type='input_image', image_url='data:x', detail='high'))
        self.assertEqual(gone[0][1], False)                                 # 用完就从平台删掉

    def test_failure_and_overtime_are_reported_and_cancelled(self):
        out, _, gone = self.run_([dict(id='r1', status='failed', error=dict(code='server_error', message='x'))])
        self.assertIsInstance(out, llm.LLMError)
        out, _, gone = self.run_([dict(id='r1', status='queued')], timeout=-1)
        self.assertIn('还没算完', str(out))
        self.assertTrue(gone[0][1])
        out, _, _ = self.run_([dict(self.DONE, status='incomplete', output=[])])
        self.assertEqual(out['choices'][0]['finish_reason'], 'length')


class Alive(unittest.TestCase):
    def test_long_calls_keep_the_connection_alive(self):
        import socket
        s = socket.socket()
        self.addCleanup(s.close)
        llm._beat(s)
        self.assertTrue(s.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE))


if __name__ == '__main__':
    unittest.main()
