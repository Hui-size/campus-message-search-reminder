"""Authenticated, transient media preview. Only confirmed text enters chat-imports."""
import io
from functools import lru_cache
from threading import Lock

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from app.contracts import ContractError
from app.core.config import uid
from app.media_setup import MODEL_DIR

LIMIT = 20 * 1024 * 1024
RATE = 16000
MAX_SECONDS = 300
IMAGES = {"png": "PNG", "jpg": "JPEG", "jpeg": "JPEG", "webp": "WEBP"}
AUDIO = {"wav": "wav", "mp3": "mp3", "m4a": "mov", "aac": "aac",
         "ogg": "ogg", "opus": "ogg", "flac": "flac", "amr": "amr"}
VIDEO = {"mp4": "mov", "mov": "mov", "webm": "matroska", "mkv": "matroska"}
_slot = Lock()


@lru_cache(maxsize=1)
def _ocr():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1,
                    det_limit_type="max", det_limit_side_len=1600)


@lru_cache(maxsize=1)
def _asr():
    from sherpa_onnx import OfflineRecognizer
    if not all((MODEL_DIR / f).is_file() for f in ("model.int8.onnx", "tokens.txt")):
        raise ContractError("MODEL_UNAVAILABLE", "语音模型未安装，请运行 python backend/app/media_setup.py")
    return OfflineRecognizer.from_paraformer(
        paraformer=str(MODEL_DIR / "model.int8.onnx"),
        tokens=str(MODEL_DIR / "tokens.txt"), num_threads=2, provider="cpu",
    )


def _read_image(data, ext):
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data), formats=[IMAGES[ext]]) as image:
        if image.width * image.height > 16000000 or max(image.size) > 8192:
            raise ContractError("VALIDATION_ERROR", "图片过大，请裁剪到 1600 万像素且单边不超过 8192 像素")
        rgb = ImageOps.exif_transpose(image).convert("RGB")
        pixels = np.asarray(rgb)[:, :, ::-1].copy()
    rows, _ = _ocr()(pixels)
    return "\n".join(row[1].strip() for row in rows or [])


def _speech(data, ext):
    import av
    import numpy as np

    # Select a container explicitly. Do not let playlists open files or remote URLs.
    with av.open(io.BytesIO(data), format=(AUDIO | VIDEO)[ext],
                 options={"protocol_whitelist": "pipe"}) as container:
        if not container.streams.audio:
            raise ContractError("VALIDATION_ERROR", "未找到音轨，请选择有人声的文件")
        audio = container.streams.audio[0]
        codec = audio.codec_context
        codec.thread_count = 1
        if codec.channels > 8 or codec.rate > 192000:
            raise ContractError("VALIDATION_ERROR", "请转换为普通单声道或双声道录音")
        resampler = av.AudioResampler(format="flt", layout="mono", rate=RATE)
        samples = np.empty(RATE * MAX_SECONDS, dtype=np.float32)
        length = 0

        def collect(frame):
            nonlocal length
            for part in resampler.resample(frame):
                end = length + part.samples
                if end > samples.size:
                    raise ContractError("VALIDATION_ERROR", "音轨最长 5 分钟，请分段导入")
                samples[length:end] = part.to_ndarray().ravel()
                length = end

        for frame in container.decode(audio):
            collect(frame)
        collect(None)

    lines = []
    start = 0
    while start < length:
        end = min(start + 25 * RATE, length)
        if end < length:
            # Prefer the quietest 100 ms in the last five seconds for splitting.
            windows = samples[end - 5 * RATE:end].reshape(50, RATE // 10)
            quiet = int(np.argmin(np.mean(windows ** 2, axis=1)))
            end += (quiet - 50) * (RATE // 10) + RATE // 20
        chunk = samples[start:end]
        start = end
        if len(chunk) < RATE // 5 or np.max(np.abs(chunk)) < 0.001:
            continue
        recognizer = _asr()
        stream = recognizer.create_stream()
        stream.accept_waveform(RATE, chunk)
        recognizer.decode_stream(stream)
        if text := stream.result.text.strip():
            lines.append(text)
    return "\n".join(lines)


def recognize(data, ext):
    try:
        text = (_read_image if ext in IMAGES else _speech)(data, ext).strip()
    except ContractError:
        raise
    except ImportError as exc:
        raise ContractError("MODEL_UNAVAILABLE", "请安装后端媒体识别依赖并重启服务") from exc
    except Exception as exc:
        raise ContractError("VALIDATION_ERROR", "无法识别，请检查文件格式、内容或更换文件") from exc
    if not text:
        raise ContractError("EMPTY_FILE", "没有识别到文字或人声，请换用清晰的图片或录音")
    return text


async def preview(request: Request, ext: str):
    if ext not in IMAGES and ext not in AUDIO and ext not in VIDEO:
        raise ContractError("UNSUPPORTED_TYPE", "不支持该媒体格式")
    if not _slot.acquire(blocking=False):
        raise ContractError("MODEL_UNAVAILABLE", "正在处理其他媒体，请稍后重试")
    try:
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > LIMIT:
                raise ContractError("FILE_TOO_LARGE", "媒体文件最多 20 MiB")
            data.extend(chunk)
        if not data:
            raise ContractError("EMPTY_FILE", "文件为空")
        text = await run_in_threadpool(recognize, data, ext)
        return dict(code="OK", message="成功", request_id=uid(), data={"text": text})
    finally:
        _slot.release()
