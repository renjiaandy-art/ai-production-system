import json
import os
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

HOME = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOME/'ag'), str(HOME/'pipe')]
from core import issuetalk as K


class Talk(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        (self.dir/'web/P1').mkdir(parents=True)
        self.book = dict(code='P1', name='底座', tree=dict(p='', n='底座', kids=[dict(p='2', n='立板', q=1, k='part', rt=['LASER', 'QC'], sp2='12×400×300')]))
        self.write()
        (self.dir/'web/P1/issues.json').write_text(json.dumps([dict(id='A1', title='板厚', text='没标', action='按 12 行不行？', paths=['2']), dict(id='A2', title='孔', text='没标', paths=[])]))
        for p in (mock.patch.object(K, 'WEBD', str(self.dir/'web')), mock.patch.object(K, 'DATA', str(self.dir)), mock.patch.object(K, 'dpath', self.dpath), mock.patch.object(K, 'log', lambda s: None)):
            p.start()
            self.addCleanup(p.stop)

    def write(self):
        (self.dir/'web/P1/book.json').write_text(json.dumps(self.book))

    def dpath(self, *a):
        p = self.dir.joinpath(*a)
        p.parent.mkdir(parents=True, exist_ok=True)
        return str(p)

    def ai(self, **k):
        a = dict(dict(reply='好', ready=True, decision='件 2 板厚 12', changes=[dict(part='2', what='板厚', to='12')], missing=''), **k)
        return mock.patch.object(K.roster, 'ask', lambda *x, **y: (json.dumps(a), {}, {}))

    def test_talk_submit_dispatch_and_result(self):
        with self.ai():
            r = K.say('P1', 'A1', '李工', '行')['row']
        self.assertEqual((r['state'], r['sum']['ready'], len(r['talk'])), ('talk', True, 2))
        self.assertEqual(K.submit('P1', 'A1', '李工')['row']['state'], 'queued')
        self.assertIn('已经提交', K.say('P1', 'A1', '李工', '等等')['error'])
        jobs, ex = [], dict(issue_executor=dict(cmd=['x'], args=dict(session='s')))
        run = lambda cmd, input, **k: (jobs.append(json.loads(input)), types.SimpleNamespace(returncode=124, stdout='', stderr=''))[1]
        with mock.patch.object(K.config, 'load', lambda: ex):
            with mock.patch.object(K, 'cutoff', lambda: int(time.time())-60):
                self.assertIsNone(K.tick(run))                                # 还没到晚上 9 点
            with mock.patch.object(K, 'cutoff', lambda: int(time.time())+1):
                self.assertEqual(K.tick(run), 'P1')
                self.assertIsNone(K.tick(run))                                # 上一批没改完不派下一批
        self.assertEqual((jobs[0]['session'], jobs[0]['write']), ('s', True))
        for w in ('件 2 板厚 12', '李工：行', 'issue_done.py P1', '不下发生产'):
            self.assertIn(w, jobs[0]['text'])
        self.assertEqual(K.finish('P1', 'A1', '改成 12')['state'], 'done')
        with self.ai(reply='还要改哪', ready=False, decision=''):
            self.assertEqual(K.say('P1', 'A1', '李工', '还是不对')['row']['state'], 'talk')

    def test_unclear_answer_is_not_submitted_silently(self):
        with self.ai(reply='多厚？', ready=False, decision='', changes=[], missing='板厚'):
            K.say('P1', 'A1', '李工', '厚点')
        self.assertIn('板厚', K.submit('P1', 'A1', '李工')['error'])
        self.assertEqual(K.submit('P1', 'A1', '李工', force=True)['row']['state'], 'queued')

    def test_reply_is_kept_when_ai_is_out_of_credit(self):
        def broke(*a, **k):
            raise K.llm.LLMError('credit_balance_exhausted')
        with mock.patch.object(K.roster, 'ask', broke):
            r = K.say('P1', 'A1', '李工', '按 12 做')['row']
        self.assertIn('额度用完', r['talk'][-1]['text'])
        self.assertEqual(K.submit('P1', 'A1', '李工')['row']['state'], 'queued')

    def test_released_project_waits_for_the_owner(self):
        self.book['cutRelease'] = '1225'
        self.write()
        with self.ai():
            K.say('P1', 'A1', '李工', '行')
        self.assertEqual(K.submit('P1', 'A1', '李工')['row']['state'], 'approve')
        with mock.patch.object(K, 'cutoff', lambda: int(time.time())+1), mock.patch.object(K.config, 'load', lambda: dict(issue_executor=dict(cmd=['x']))):
            self.assertIsNone(K.tick(lambda *a, **k: self.fail('没批准就派了')))
        self.assertEqual(K.admin('P1', 'A1', 'approve', '负责人', boss=True)['row']['state'], 'queued')
        self.assertEqual(K.admin('P1', 'A1', 'cancel', '负责人', boss=True)['row']['state'], 'talk')

    def test_lost_job_is_reported(self):
        K._save('P1', 'A1', lambda r: r.update(state='working', go=int(time.time())-K.STALE-9))
        with mock.patch.object(K.config, 'load', dict):
            K.tick()
        self.assertEqual(K.view('P1')['A1']['state'], 'fail')

    def test_nine_in_the_evening_beijing(self):
        d = 1798185600                                                        # 2026-12-25 16:00 北京时间
        self.assertEqual(d % 86400, 8*3600)
        self.assertEqual(K.cutoff(d), d-19*3600)                              # 昨晚 9 点
        self.assertEqual(K.cutoff(d+5*3600), d+5*3600)                        # 正好 9 点
        self.assertEqual(K.cutoff(d+4*3600+3599), d-19*3600)
        self.assertEqual(K.cutoff(d+9*3600), d+5*3600)                        # 过了半夜还算这一批

    def test_machine_off_for_too_long_waits_for_next_evening(self):
        K._save('P1', 'A1', lambda r: r.update(state='queued', sent=int(time.time())-90000, talk=[]))
        with mock.patch.object(K, 'cutoff', lambda: int(time.time())-K.LATE-5), mock.patch.object(K.config, 'load', lambda: dict(issue_executor=dict(cmd=['x']))):
            self.assertIsNone(K.tick(lambda *a, **k: self.fail('不该派')))

    def test_every_step_is_kept_and_tampering_shows(self):
        with self.ai():
            K.say('P1', 'A1', '李工', '行', email='li@x.com')
        K.submit('P1', 'A1', '李工', email='li@x.com')
        K.finish('P1', 'A1', '改成 12')
        h = K.history('P1')
        self.assertEqual([r['act'] for r in h['rows']], ['改好', '提交', '回复'])
        self.assertEqual((h['broken'], h['rows'][-1]['email'], h['rows'][-1]['text']), (0, 'li@x.com', '行'))
        (self.dir/'web/P1/issues.json').write_text('[]')                      # 问题删了，档案还在
        self.assertEqual(len(K.history('P1')['rows']), 3)
        f = next((self.dir/'issue/_log').iterdir())
        f.write_text(f.read_text().replace('"行"', '"不行"'))
        self.assertEqual(K.history()['broken'], 1)

    def test_only_the_sender_or_the_boss_can_take_it_back(self):
        with self.ai():
            K.say('P1', 'A1', '李工', '行', email='li@x.com')
        K.submit('P1', 'A1', '李工', email='li@x.com')
        self.assertIn('error', K.admin('P1', 'A1', 'cancel', '王工', 'wang@x.com'))
        self.assertIn('error', K.admin('P1', 'A1', 'approve', '李工', 'li@x.com'))
        self.assertEqual(K.admin('P1', 'A1', 'cancel', '李工', 'li@x.com')['row']['state'], 'talk')

    def test_recording_is_kept_even_if_not_understood(self):
        wav = b'RIFF'+b'0'*5000
        self.assertIn('没有听到声音', K.voice('P1', b'RIFF'+bytes(5000))['error'])
        with mock.patch.object(K, '_asr', side_effect=RuntimeError('没有')):
            j = K.voice('P1', wav)
        self.assertTrue(j['audio'] and not j['text'])
        self.assertEqual(K.audio('P1', j['audio']), wav)
        self.assertIsNone(K.audio('P1', '../../config.json'))
        self.assertIn('error', K.voice('P1', b'xx'))
        with self.ai():
            self.assertEqual(K.say('P1', 'A1', '李工', '见录音', audio_file=j['audio'])['row']['talk'][0]['audio'], j['audio'])
            self.assertNotIn('audio', K.say('P1', 'A1', '李工', '行', audio_file='20260101000000_00000000.wav')['row']['talk'][2])

    def test_unknown_issue_and_empty_reply(self):
        self.assertIn('error', K.say('P1', 'ZZ', '李工', '行'))
        self.assertIn('error', K.say('P1', 'A1', '李工', '  '))
        self.assertIn('error', K.submit('P1', 'A2', '李工'))


if __name__ == '__main__':
    unittest.main()
