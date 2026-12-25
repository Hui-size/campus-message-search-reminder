"""Install the pinned CPU speech model at setup time, never on user requests."""
from hashlib import file_digest
from pathlib import Path
import shutil
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen

MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "paraformer"
NAME = "sherpa-onnx-paraformer-zh-small-2024-03-09"
URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{NAME}.tar.bz2"
SHA256 = "da92b3db5218c5be53aad53e57d1b6e63e7fc98a0e054fbdd6dbe18e9c6b1450"


def install(archive=None):
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=MODEL_DIR) as tmp:
        if not archive:
            archive = Path(tmp) / "model.tar.bz2"
            with urlopen(URL, timeout=120) as response, archive.open("wb") as output:
                shutil.copyfileobj(response, output)
        with open(archive, "rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != SHA256:
                raise ValueError("语音模型校验失败，请重新下载")
        with tarfile.open(archive, "r:bz2") as tar:
            for name in ("tokens.txt", "model.int8.onnx", "README.md"):
                target = Path(tmp) / name
                with tar.extractfile(f"{NAME}/{name}") as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                target.replace(MODEL_DIR / name)
    print("已安装中文语音模型", MODEL_DIR)


if __name__ == "__main__":
    install(sys.argv[1] if len(sys.argv) > 1 else None)
