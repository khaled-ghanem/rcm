import sys
import types

import pytest

from rcm.dictation import engine


class FakeModel:
    loads: list[str] = []

    def __init__(self, path, device, compute_type):
        self.device = device
        FakeModel.loads.append(device)

    def transcribe(self, path, **_):
        if self.device != "cpu":  # the GPU (auto or cuda) cannot run: no CUDA libraries
            raise RuntimeError("Library libcublas.so.12 is not found or cannot be loaded")
        segment = types.SimpleNamespace(text=" chest pain since two hours ")
        return iter([segment]), types.SimpleNamespace(language="en", duration=2.04)


@pytest.fixture()
def fake_whisper(monkeypatch):
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeModel))
    monkeypatch.setattr(engine.Transcriber, "_shared", {})
    monkeypatch.setattr(engine.Transcriber, "_on_cpu", set())
    FakeModel.loads = []


def test_a_gpu_without_cuda_libraries_falls_back_to_the_cpu_once(fake_whisper):
    first = engine.Transcriber("models/x", "auto", "int8")
    assert first.transcribe("a.webm") == {"text": "chest pain since two hours", "language": "en", "duration_s": 2.0}
    later = engine.Transcriber("models/x", "auto", "int8")  # another request: straight to the CPU
    assert later.key[1] == "cpu" and later.transcribe("b.webm")["text"]
    assert FakeModel.loads == ["auto", "cpu"]


def test_other_errors_and_a_chosen_device_are_not_hidden(fake_whisper, monkeypatch):
    with pytest.raises(RuntimeError):
        engine.Transcriber("models/y", "cuda", "int8").transcribe("a.webm")  # cuda was asked for: say so

    def broken(self, path, **_):
        raise RuntimeError("Invalid data found when processing input")

    monkeypatch.setattr(FakeModel, "transcribe", broken)
    with pytest.raises(RuntimeError, match="Invalid data"):
        engine.Transcriber("models/z", "auto", "int8").transcribe("a.webm")
