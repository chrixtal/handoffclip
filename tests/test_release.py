"""公開前檢查與匯出（D01、D02）。敏感字串都在測試裡臨時組出來，不寫死在檔案中。"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401  設定匯入路徑

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import audit_release  # noqa: E402


def listed():
    lines = (ROOT / "tools" / "community_files.txt").read_text(encoding="utf-8").splitlines()
    return [x.strip() for x in lines if x.strip() and not x.startswith("#")]


def export(dest):
    """回傳 (結束碼, 畫面文字)。由 Python 啟動時，公司的加密軟體可能把 .py 加密，這時腳本要擋下來（結束碼 3）。"""
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools" / "export_community.ps1"), str(dest),
                        "-Python", sys.executable], capture_output=True, stdin=subprocess.DEVNULL, creationflags=0x08000000)
    return r.returncode, r.stdout.decode("utf-8", "replace")


class Release(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="mr_release_"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_audit_finds_planted_problems(self):
        slash = "\\"
        plant = {"a.py": f"P = r'C:{slash}Users{slash}somebody{slash}x'", "b.md": "找 someone" + "@" + "company.com.tw",
                 "c.json": "gh" + "p_" + "a" * 36, "d.txt": "甲客戶專用", "e.py": str(ROOT)}
        for name, text in plant.items():
            (self.dir / name).write_text(text, encoding="utf-8")
        (self.dir / "會議.m4a").write_bytes(b"x")
        (self.dir / "config.json").write_text("{}", encoding="utf-8")
        (self.dir / "f.py").write_bytes(b"%TSD-Header-###%\xff\xfe\x81")
        (self.dir / "ok.md").write_text("someone@example.com、C:\\Users\\Public、%LOCALAPPDATA%", encoding="utf-8")
        hit = {p[0] for p in audit_release.audit_source(self.dir, ["甲客戶"])}
        self.assertEqual(hit, {*plant, "會議.m4a", "config.json", "f.py"})

    def test_export_only_listed_files(self):
        dest = self.dir / "out"
        code, said = export(dest)
        files = listed()
        self.assertIn(code, (0, 3), said)
        self.assertEqual(audit_release.audit_source(dest), [])
        got = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}
        self.assertEqual(got, set(files))
        self.assertNotIn("CLAUDE.md", got)
        self.assertFalse((dest / ".git").exists())
        self.assertEqual(export(dest)[0], 2)                  # 不覆蓋既有資料夾

    def test_imports_are_all_listed(self):
        """程式用到的每個自家模組都要在清單上，否則別人拿到的原始碼跑不起來。"""
        import ast
        files = listed()
        own = {p.stem for p in ROOT.glob("*.py")}
        for f in files:
            if f.endswith(".py") and "/" not in f:
                for n in ast.walk(ast.parse((ROOT / f).read_text(encoding="utf-8"))):
                    names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []
                    for m in names:
                        if m.split(".")[0] in own:
                            self.assertIn(m.split(".")[0] + ".py", files, f)


if __name__ == "__main__":
    unittest.main()
