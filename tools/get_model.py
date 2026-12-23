"""下載語音模型到 models/，供打包隨身版或離線開發使用。用法：python tools/get_model.py [small]

可用的模型：base、small、medium、large-v3-turbo。來源是 Hugging Face（見 THIRD_PARTY_NOTICES.md）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import transcribe  # noqa: E402


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "small"
    dest = transcribe.MODELS_DIR / name
    if (dest / "model.bin").exists():
        print(f"已經有了：{dest}")
        return
    last = [None]

    def show(frac, msg):
        step = int((frac or 0) * 10)
        if step != last[0]:
            last[0] = step
            print(msg, flush=True)
    import huggingface_hub  # noqa: F401
    path = Path(transcribe.ensure_model(name, show))
    if path != dest:                 # 以前下載過，在 Hugging Face 的快取裡：複製一份
        import shutil
        shutil.copytree(path, dest)
        (dest / ".complete").touch()
    if not (dest / "model.bin").exists():
        sys.exit("下載失敗：找不到 model.bin")
    print(f"完成：{dest}")


if __name__ == "__main__":
    main()
