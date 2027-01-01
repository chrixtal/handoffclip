"""開會或電腦忙碌時暫停轉逐字稿：什麼時候停、什麼時候接著轉、排隊，以及真的凍結另一個行程。不載入語音模型。"""
import json
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from support import AppCase, app_module

import pacer
import worker

COUNT = "import sys, time\nn = 0\nwhile True:\n    n += 1\n    print(n, flush=True)\n    time.sleep(0.01)\n"


class Rules(unittest.TestCase):
    """用假的時鐘與 CPU 用量，只測判斷。"""

    def setUp(self):
        self.now, self.cpu = 0.0, 0.0
        self.p = pacer.Pacer(clock=lambda: self.now)
        self.p.load.others = lambda now: self.cpu

    def run_for(self, seconds, cpu, meeting=False, **kw):
        self.cpu, seen = cpu, []
        for _ in range(int(seconds / 2)):
            self.now += 2
            seen.append(self.p.check(meeting, **kw))
        return seen

    def test_meeting_stops_at_once_and_continues_at_once(self):
        self.assertEqual(self.p.check(True), "meeting")
        self.assertIsNone(self.p.check(False))

    def test_busy_computer(self):
        self.assertEqual(set(self.run_for(60, 0.5)), {None}, "不算太忙就不要停")
        self.assertEqual(self.run_for(2, 0.7), ["cpu"])
        self.assertEqual(set(self.run_for(120, 0.5)), {"cpu"}, "剛好在門檻附近不可以一直停停走走")
        self.assertEqual(set(self.run_for(pacer.CALM_FOR - 2, 0.1)), {"cpu"})
        self.run_for(2, 0.5)                                     # 中間又忙了一下，重新計算
        self.assertEqual(set(self.run_for(pacer.CALM_FOR, 0.1)), {"cpu"})
        self.assertEqual(self.run_for(2, 0.1), [None])

    def test_cpu_rule_can_be_turned_off(self):
        self.assertEqual(self.run_for(2, 0.9), ["cpu"])
        self.assertEqual(self.run_for(2, 0.9, watch_cpu=False), [None])
        self.assertEqual(self.run_for(2, 0.9, meeting=True, watch_cpu=False), ["meeting"])

    def test_one_at_a_time_in_order(self):
        log, inside, gates = [], [], [threading.Event() for _ in range(3)]

        def job(i):
            with self.p.turn(lambda why: log.append((i, why))):
                inside.append(i)
                gates[i].wait(5)
        threads = []
        for i in range(3):
            threads.append(threading.Thread(target=job, args=(i,), daemon=True))
            threads[-1].start()
            self.until(lambda: len(self.p.line) == i + 1)
        self.until(lambda: len(log) == 2)
        self.assertEqual((inside, sorted(log)), ([0], [(1, "line"), (2, "line")]))
        self.p.check(True)
        gates[0].set()
        self.until(lambda: (1, "meeting") in log)
        self.assertEqual(inside, [0], "會議中不可以開始轉下一場")
        self.p.check(False)
        self.until(lambda: inside == [0, 1])
        gates[1].set()
        self.until(lambda: inside == [0, 1, 2])
        gates[2].set()
        for t in threads:
            t.join(5)
        self.assertEqual(self.p.line, [])

    def test_failed_job_gives_up_its_place(self):
        with self.assertRaises(RuntimeError), self.p.turn(lambda why: None):
            raise RuntimeError("轉錄失敗")
        with self.p.turn(lambda why: self.fail("不該等待")):
            pass

    def until(self, ok):
        end = time.monotonic() + 5
        while not ok():
            self.assertLess(time.monotonic(), end, "等待逾時")
            time.sleep(0.005)


class RealProcess(unittest.TestCase):
    """真的凍結與解凍一個行程。"""

    def start(self, code):
        # 虛擬環境的 python.exe 只是啟動器，直接開真正的直譯器才凍結得到
        p = subprocess.Popen([getattr(sys, "_base_executable", sys.executable), "-c", code], stdout=subprocess.PIPE, creationflags=worker.FLAGS)
        self.addCleanup(p.wait)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.kill)
        return p

    def test_freeze_and_continue(self):
        proc, seen = self.start(COUNT), []
        threading.Thread(target=lambda: [seen.append(int(x)) for x in proc.stdout], daemon=True).start()
        p = pacer.Pacer()
        p.load.others = lambda now: 0.0
        time.sleep(0.5)
        p.attach(proc.pid)
        self.assertGreater(len(seen), 5)
        p.check(True)
        self.assertTrue(p.frozen)
        time.sleep(0.2)
        n = len(seen)
        time.sleep(0.6)
        self.assertEqual(len(seen), n, "凍結後還在跑")
        p.check(True)                                            # 重複檢查不可以多凍結一層，否則解不開
        p.check(False)
        time.sleep(0.4)
        self.assertGreater(len(seen), n, "解凍後沒有繼續")
        self.assertEqual(seen, list(range(1, len(seen) + 1)), "接著跑的內容有遺漏")

    def test_job_starting_during_meeting_is_frozen(self):
        proc, p = self.start(COUNT), pacer.Pacer()
        p.hold = "meeting"
        p.attach(proc.pid)
        self.assertTrue(p.frozen)

    def test_own_work_is_not_counted(self):
        """轉逐字稿自己把 CPU 用滿，不可以被當成「電腦忙碌」而停掉自己。"""
        proc, load = self.start("while True: pass"), pacer.Load()
        load.watch(proc.pid)
        a = load._mine()
        time.sleep(1)
        used = load._mine() - a
        self.assertGreater(used, 0.5e7, "沒有算到那個行程的用量")
        load.watch(None)
        self.assertGreaterEqual(load._mine(), a + used, "行程結束後，用掉的時間要留著，否則會算成其他程式的")


class Worker(unittest.TestCase):
    def run_fake(self, code):
        """把轉逐字稿的行程換成一小段程式，測主程式這一端。"""
        got, real = [], subprocess.Popen
        with mock.patch.object(worker.transcribe, "ensure_model", lambda *a: "x"), \
                mock.patch.object(worker.subprocess, "Popen", lambda cmd, **kw: real([sys.executable, "-c", code], **kw)):
            p = pacer.Pacer()
            with p.turn(lambda why: None):
                worker.run(p, "a", "b", "small", "zh-Hant", lambda f, m: got.append((f, m)))
        return got

    def test_progress_and_noise(self):
        lines = [json.dumps({"kind": "start", "pid": 0}), "some library warning", "123", json.dumps({"kind": "progress", "frac": 0.5, "text": "一半"}), json.dumps({"kind": "done"})]
        self.assertEqual(self.run_fake(f"print({chr(10).join(lines)!r})"), [(0.5, "一半")])

    def test_error_is_reported(self):
        with self.assertRaisesRegex(RuntimeError, "無法讀取音訊"):
            self.run_fake(f"print({json.dumps({'kind': 'error', 'text': '無法讀取音訊'})!r})")

    def test_crash_is_reported(self):
        with self.assertRaisesRegex(RuntimeError, "意外結束[\\s\\S]*ZeroDivisionError"):
            self.run_fake("1/0")

    def test_real_entry_point(self):
        """真的用 app.py --transcribe 開一次：不存在的檔案要回報原因，而不是開出視窗或卡住。"""
        job = {"media": "不存在.m4a", "out": "x", "model": "small", "language": "zh-Hant", "models": "不存在", "custom": {}, "speed": "x"}
        r = subprocess.run([sys.executable, str(worker.APP_DIR / "app.py"), worker.FLAG, json.dumps(job)], capture_output=True, timeout=60)
        msgs = [json.loads(x) for x in r.stdout.splitlines()]
        self.assertEqual([m["kind"] for m in msgs][::len(msgs) - 1], ["start", "error"])
        self.assertEqual(r.returncode, 1)

    def test_clock_skips_frozen_time(self):
        c = worker.ActiveClock()
        c.last -= 100                                            # 假裝上一次跳動之後凍結了 100 秒
        c0 = time.monotonic()
        time.sleep(c.STEP * 1.6)
        self.assertAlmostEqual(c() - c0, c.STEP * 1.6 - 100, delta=1)


class InApp(AppCase):
    """主視窗：前一場還在轉，下一場會議開始。"""

    def setUp(self):
        super().setUp()
        self.app.pacer.load.others = lambda now: 0.0
        self.busy_mic = False
        p = mock.patch.object(app_module.meetwatch, "mic_busy_by_meeting_app", lambda: self.busy_mic)
        p.start()
        self.addCleanup(p.stop)

    def fake_transcribe(self, folder, model=None):
        """和真的一樣經過排隊，只是不開行程。"""
        with self.app.pacer.turn(lambda why: self.app.q.put(("status", app_module.WAITING[why]))):
            self.app.pacer.pid = 0xFFFFFFFC                       # 不存在的行程：凍結不到任何東西，但畫面流程一樣
            super().fake_transcribe(folder, model)

    def test_next_meeting_holds_then_continues(self):
        self.gate = threading.Event()
        a = self.record("甲", wait=False)
        self.pump(lambda: self.app.pacer.line)
        self.app.start_record(auto_name="Google Meet")
        b = self.app.rec.folder
        self.assertEqual(self.app.pacer.hold, "meeting", "一開錄就要停，不可以等下一次檢查")
        self.assertIn("逐字稿先暫停", self.app.status_var.get())
        self.busy_mic = True
        self.app.suppress = True
        self.app.stop_record()                                    # 會議中途手動停止錄製，會議還在開
        self.app.pace()
        self.assertEqual(self.app.pacer.hold, "meeting")
        self.pump(lambda: len(self.app.pacer.line) == 2)          # 第二場錄完，排在第一場後面
        self.busy_mic = False
        self.app.pace()
        self.assertIsNone(self.app.pacer.hold)
        self.gate.set()
        self.pump()
        self.assertTrue((a / "transcript.txt").exists() and (b / "transcript.txt").exists())

    def test_status_says_paused(self):
        """停住之後才送到的進度不顯示，否則整場會議都停在「轉逐字稿中… 55%」。"""
        self.app.start_record(auto_name="Teams")
        before = self.app.status_var.get()
        self.app.q.put(("progress", "轉逐字稿中… 55%", 0.55))
        self.pump(lambda: self.app.q.empty())
        self.assertEqual(self.app.status_var.get(), before)
        self.app.stop_record()
        self.assertIsNone(self.app.pacer.hold, "會議結束就要馬上接著轉")
        self.app.q.put(("progress", "轉逐字稿中… 56%", 0.56))
        self.pump(lambda: "56%" in self.app.status_var.get())

    def test_failed_start_does_not_leave_it_stuck(self):
        from support import FakeRecorder
        FakeRecorder.fail_next = 1
        self.app.start_record(auto_name="Teams")
        self.assertIsNone(self.app.rec)
        self.app.pace()
        self.assertIsNone(self.app.pacer.hold)

    def test_recording_never_depends_on_pausing(self):
        """暫停檢查壞掉時，手動錄製與自動開錄都要照常。"""
        def broken(*a, **k):
            raise OSError("模擬：檢查失敗")
        self.app.pacer.check = broken
        self.app.start_record()
        self.assertIsNotNone(self.app.rec)
        self.app.stop_record()
        self.pump()
        with mock.patch.object(app_module.meetwatch, "current_meeting", lambda: "Zoom"):
            self.pump(lambda: self.app.rec, timeout=10)
        self.app.stop_record()

    def test_settings(self):
        self.app.hold_meeting.set(False)
        self.app.save_config()
        self.assertIs(json.loads((self.dir / "config.json").read_text(encoding="utf-8"))["hold_meeting"], False)
        self.app.start_record(auto_name="Teams")
        self.assertIsNone(self.app.pacer.hold)
        self.app.stop_record()

    def test_unknown_microphone_state_keeps_running(self):
        self.busy_mic = None                                      # 讀取失敗：不可以從此停住不轉
        self.app.pace()
        self.assertIsNone(self.app.pacer.hold)


if __name__ == "__main__":
    unittest.main()
