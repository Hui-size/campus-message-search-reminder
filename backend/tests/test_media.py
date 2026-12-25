"""Media preview is independent of RAG and never writes to the workspace."""
from io import BytesIO
import wave

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app.api import media
from app.contracts import ContractError
from app.main import create_app
from test_persistent import Api, account, settings


def test_preview_boundaries(tmp_path, monkeypatch):
    with TestClient(create_app(settings=settings(tmp_path))) as raw:
        api = Api(raw)
        path = "media-preview?ext="
        api.call("POST", path + "png", 401, content=b"x")
        account(api)
        api.call("POST", path + "exe", 415, content=b"x")
        api.call("POST", path + "jpg", 422, content=b"")
        for ext in ["png", "wav", "mp4"]:
            api.call("POST", path + ext, 422, content=b"broken")
        image = BytesIO()
        Image.new("RGB", (80, 80), "white").save(image, "PNG")
        monkeypatch.setattr(media, "_ocr", lambda: lambda _: (None, None))
        api.call("POST", path + "png", 422, content=image.getvalue())
        monkeypatch.setattr(media, "_ocr", lambda: lambda _: ([(None, "周五交作业", 1)], None))
        result = api.call("POST", path + "png", content=image.getvalue())
        assert result == {"text": "周五交作业"}
        assert api.call("GET", "kbs") == []
        monkeypatch.setattr(media, "LIMIT", 10)
        api.call("POST", path + "png", 413, content=b"1" * 11)


def test_audio_limits(monkeypatch):
    audio = BytesIO()
    with wave.open(audio, "wb") as writer:
        writer.setparams((1, 2, 16000, 0, "NONE", ""))
        writer.writeframes(bytes(64000))
    with pytest.raises(ContractError, match="没有识别"):
        media.recognize(audio.getvalue(), "wav")
    monkeypatch.setattr(media, "MAX_SECONDS", 1)
    with pytest.raises(ContractError, match="最长"):
        media.recognize(audio.getvalue(), "wav")
