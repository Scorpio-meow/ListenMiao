import json
import threading
import time
import unicodedata
from dataclasses import replace

import pytest

from app import exports as exports_module
from app.exports import ExportBusy, ExportContext, render, render_in_turn, text_columns, wrap_line
from app.transcript import Segment, Speaker, Transcript

CONTEXT = ExportContext(title="會議.m4a", font="Microsoft JhengHei", video_size=None)


def _with_speakers() -> Transcript:
    return Transcript(
        text="你好嗨再見",
        segments=[
            Segment(start=0.0, end=1.5, text="你好", speaker="S1"),
            Segment(start=1.5, end=2.0, text="嗨", speaker="S1"),
            Segment(start=3661.25, end=3662.5, text="再見", speaker="S2"),
        ],
        audio_seconds=3663.0,
        processing_seconds=12.5,
        speakers=[
            Speaker(id="S1", name="小明", seconds=2.0, voice_id="v1", similarity=0.81),
            Speaker(id="S2", name="說話者 2", seconds=1.25, voice_id=None, similarity=None),
        ],
        speakers_error=None,
    )


def _without_speakers(segments: list[Segment]) -> Transcript:
    return Transcript(
        text="原始全文",
        segments=segments,
        audio_seconds=5.0,
        processing_seconds=1.0,
        speakers=None,
        speakers_error=None,
    )


def test_txt_groups_consecutive_segments_by_speaker():
    assert render(_with_speakers(), "txt", CONTEXT) == "小明：你好\n嗨\n\n說話者 2：再見\n"


def test_txt_without_speakers_lists_segments():
    transcript = _without_speakers([Segment(0.0, 1.0, "一", None), Segment(1.0, 2.0, "二", None)])
    assert render(transcript, "txt", CONTEXT) == "一\n二\n"


def test_txt_without_segments_falls_back_to_full_text():
    assert render(_without_speakers([]), "txt", CONTEXT) == "原始全文\n"


def test_srt_numbers_cues_and_formats_hours():
    expected = (
        "1\n00:00:00,000 --> 00:00:01,500\n小明：你好\n"
        "\n"
        "2\n00:00:01,500 --> 00:00:02,000\n小明：嗨\n"
        "\n"
        "3\n01:01:01,250 --> 01:01:02,500\n說話者 2：再見\n"
    )
    assert render(_with_speakers(), "srt", CONTEXT) == expected


def test_vtt_escapes_markup_in_text_and_voice():
    transcript = Transcript(
        text="",
        segments=[Segment(start=0.0, end=1.0, text="a<b>&c", speaker="S1")],
        audio_seconds=1.0,
        processing_seconds=0.1,
        speakers=[Speaker(id="S1", name="A&B", seconds=1.0, voice_id=None, similarity=None)],
        speakers_error=None,
    )
    assert (
        render(transcript, "vtt", CONTEXT) == "WEBVTT\n\n00:00:00.000 --> 00:00:01.000\n<v A&amp;B>a&lt;b&gt;&amp;c\n"
    )


def test_json_marks_names_matched_from_the_voice_library_without_voice_ids():
    payload = json.loads(render(_with_speakers(), "json", CONTEXT))
    assert payload["segments"][0] == {"start": 0.0, "end": 1.5, "text": "你好", "speaker": "S1", "speaker_name": "小明"}
    assert payload["speakers"] == [
        {"id": "S1", "name": "小明", "seconds": 2.0, "voice_match": True, "similarity": 0.81},
        {"id": "S2", "name": "說話者 2", "seconds": 1.25, "voice_match": False, "similarity": None},
    ]
    assert payload["audio_seconds"] == 3663.0


def test_json_does_not_call_a_remembered_voice_a_match():
    transcript = _with_speakers()
    remembered = replace(transcript.speakers[0], similarity=None)
    payload = json.loads(render(replace(transcript, speakers=[remembered, transcript.speakers[1]]), "json", CONTEXT))
    assert payload["speakers"][0] == {
        "id": "S1",
        "name": "小明",
        "seconds": 2.0,
        "voice_match": False,
        "similarity": None,
    }


def test_json_without_speakers_has_no_speaker_fields():
    payload = json.loads(render(_without_speakers([Segment(0.0, 1.0, "一", None)]), "json", CONTEXT))
    assert payload["segments"] == [{"start": 0.0, "end": 1.0, "text": "一"}]
    assert "speakers" not in payload


def test_negative_start_is_clamped_to_zero():
    transcript = _without_speakers([Segment(-0.2, 1.0, "一", None)])
    assert render(transcript, "srt", CONTEXT).startswith("1\n00:00:00,000 --> 00:00:01,000\n")


def test_unknown_format_is_rejected():
    with pytest.raises(ValueError):
        render(_with_speakers(), "pdf", CONTEXT)


def test_transcript_round_trips_through_dict():
    transcript = _with_speakers()
    assert Transcript.from_dict(transcript.to_dict()) == transcript


def test_ass_uses_configured_font_and_escapes_override_codes():
    transcript = _without_speakers([Segment(3661.257, 3662.5, r"a{\b1}b", None)])
    text = render(transcript, "ass", CONTEXT)
    assert "Style: Default,Microsoft JhengHei,64," in text
    assert "Dialogue: 0,1:01:01.26,1:01:02.50,Default,,0,0,0,,a｛＼b1｝b" in text


def test_ass_prefixes_speaker_names():
    text = render(_with_speakers(), "ass", CONTEXT)
    assert "Dialogue: 0,0:00:00.00,0:00:01.50,Default,小明,0,0,0,,小明：你好" in text


def test_md_lists_speakers_and_turns():
    text = render(_with_speakers(), "md", CONTEXT)
    assert text.startswith("# 會議.m4a\n\n- 長度：01:01:03\n- 說話者：小明（00:00:02）、說話者 2（00:00:01）\n")
    assert "[00:00:00] **小明**：你好 嗨" in text
    assert "[01:01:01] **說話者 2**：再見" in text


def test_md_splits_long_turns():
    segments = [Segment(i * 50.0, i * 50.0 + 10, f"第{i}句", None) for i in range(4)]
    lines = [line for line in render(_without_speakers(segments), "md", CONTEXT).splitlines() if line.startswith("[")]
    assert lines == ["[00:00:00] 第0句 第1句 第2句", "[00:02:30] 第3句"]


def test_docx_is_a_word_document():
    import io
    import zipfile

    data = render(_with_speakers(), "docx", CONTEXT)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        document = archive.read("word/document.xml").decode("utf-8")
        assert "[Content_Types].xml" in archive.namelist()
    assert "會議.m4a" in document
    assert "小明：" in document


LONG_LINE = "這支影片的每一句字幕都很長而且中間完全沒有任何標點符號"


def _ass_layout(text: str) -> tuple[int, int, int, int, list[list[str]]]:
    lines = text.splitlines()
    resolution = dict(line.split(": ", 1) for line in lines if line.startswith(("PlayResX: ", "PlayResY: ")))
    style = next(line for line in lines if line.startswith("Style: ")).split(",")
    dialogues = [line.split(",", 9)[9].split("\\N") for line in lines if line.startswith("Dialogue: ")]
    margins = int(style[19]) + int(style[20])
    return int(resolution["PlayResX"]), int(resolution["PlayResY"]), int(style[2]), margins, dialogues


def _widest_possible(line: str, font_size: int) -> float:
    return sum(font_size if unicodedata.east_asian_width(ch) in "WFA" else font_size / 2 for ch in line)


@pytest.mark.parametrize(
    "video_size", [(720, 1280), (1080, 1920), (1080, 1350), (1080, 1080), (1440, 1080), (1920, 1080), (3840, 2160)]
)
def test_ass_lines_stay_inside_the_frame_for_every_aspect(video_size):
    transcript = _without_speakers([Segment(0.0, 4.0, LONG_LINE * 2, None)])
    width, height, font_size, margins, dialogues = _ass_layout(
        render(transcript, "ass", ExportContext("影片.mp4", "Font", video_size))
    )
    _, reference_height, reference_font, _, _ = _ass_layout(render(transcript, "ass", CONTEXT))
    assert width / height == pytest.approx(video_size[0] / video_size[1], rel=0.005)
    assert font_size / min(width, height) == reference_font / reference_height
    assert all(_widest_possible(line, font_size) <= width - margins for line in dialogues[0])
    assert "".join(dialogues[0]) == LONG_LINE * 2


def test_portrait_video_gets_a_portrait_canvas_and_two_even_lines():
    transcript = _without_speakers([Segment(0.0, 4.0, LONG_LINE, None)])
    text = render(transcript, "ass", ExportContext("影片.mp4", "Font", (720, 1280)))
    assert "PlayResX: 1080\nPlayResY: 1920\n" in text
    assert text.endswith(",,這支影片的每一句字幕都很長而\\N且中間完全沒有任何標點符號\n")


@pytest.mark.parametrize("video_size", [(1920, 1080), None])
def test_landscape_video_and_audio_keep_the_1080p_canvas_and_unwrapped_lines(video_size):
    transcript = _without_speakers([Segment(0.0, 4.0, LONG_LINE, None)])
    text = render(transcript, "ass", ExportContext("影片.mp4", "Font", video_size))
    assert "PlayResX: 1920\nPlayResY: 1080\n" in text
    assert text.endswith(f",,{LONG_LINE}\n")


def test_speaker_name_counts_toward_the_line_width():
    transcript = _with_speakers()
    long = replace(transcript, segments=[replace(transcript.segments[0], text=LONG_LINE)])
    _, _, _, _, dialogues = _ass_layout(render(long, "ass", ExportContext("影片.mp4", "Font", (720, 1280))))
    assert dialogues[0] == ["小明：這支影片的每一", "句字幕都很長而且中間", "完全沒有任何標點符號"]


def test_line_breaks_typed_by_the_user_are_kept():
    transcript = _without_speakers([Segment(0.0, 1.0, "第一行\n第二行", None)])
    assert render(transcript, "ass", CONTEXT).endswith(",,第一行\\N第二行\n")


def test_wrapping_keeps_latin_words_whole_and_punctuation_off_line_starts():
    text = "最近 KOIZUMI 他們家的無線離子夾出第二代了，用起來超滑順不會卡頭髮「真的」很好用"
    for limit in range(14, 40):
        lines = wrap_line(text, limit)
        assert all(text_columns(line) <= limit for line in lines)
        assert any("KOIZUMI" in line for line in lines)
        assert not any(line[0] in "，」" or line[-1] == "「" for line in lines)
        assert "".join(lines).replace(" ", "") == text.replace(" ", "")


def test_wrapping_breaks_a_word_longer_than_the_line():
    assert wrap_line("a" * 25, 10) == ["a" * 9, "a" * 9, "a" * 7]


def test_wrapping_leaves_blank_text_alone():
    assert wrap_line(" " * 40, 10) == [" " * 40]


def test_md_escapes_links_and_html_from_the_recording():
    segments = [Segment(0.0, 1.0, "請點 [這裡](http://evil.example) 或 <img src=x>", None)]
    text = render(_without_speakers(segments), "md", ExportContext(title="a[1].m4a", font="Font", video_size=None))
    assert text.startswith("# a\\[1\\].m4a\n")
    assert "請點 \\[這裡\\](http://evil.example) 或 \\<img src=x\\>" in text


def test_srt_shows_markup_from_the_recording_as_text():
    segment = Segment(0.0, 1.0, "a < b <font color=red>x</font> {\\\\an8}y".replace("\\\\", chr(92)), None)
    text = render(Transcript(segment.text, [segment], 1.0, 0.1, None, None), "srt", CONTEXT)
    assert "a ＜ b ＜font color=red>x＜/font> ｛" + chr(92) + "an8}y" in text


def test_a_speaker_named_like_a_time_line_does_not_break_the_srt():
    speakers = [Speaker("S1", "00:00:01,000 --> 00:00:09,000", 1.0, None, None)]
    transcript = Transcript("你好", [Segment(0.0, 1.0, "你好 -->", "S1")], 1.0, 0.1, speakers, None)
    text = render(transcript, "srt", CONTEXT)
    assert text.count("-->") == 1
    assert "00:00:01,000 --＞ 00:00:09,000" in text


def test_every_format_character_is_treated_as_invisible():
    import unicodedata

    from app.transcript import visible

    hidden = "".join(map(chr, (0x34F, 0x115F, 0x3164, 0xFFA0, 0x2800, 0x180B, 0xE0080, 0xE01F0, 0xFFFE, 0x1FFFF)))
    formats = "".join(chr(code) for code in range(0x110000) if unicodedata.category(chr(code)) in ("Cc", "Cf"))
    assert visible(f"看{hidden}{formats}得見") == "看得見"


def test_wrapping_a_long_line_measures_it_only_a_few_times(monkeypatch):
    fills = []
    measure = exports_module._line_starts

    def counted(sizes, limit):
        fills.append(limit)
        return measure(sizes, limit)

    monkeypatch.setattr(exports_module, "_line_starts", counted)
    lines = wrap_line("字" * 3000, 4000)
    assert [len(line) for line in lines] == [1500, 1500]
    assert len(fills) <= 14


def test_wrapping_picks_the_narrowest_width_that_keeps_the_line_count():
    text = "最近 KOIZUMI 他們家的無線離子夾出第二代了，用起來超滑順不會卡頭髮「真的」很好用"
    for limit in range(14, 60):
        atoms = exports_module._atoms(text, limit)
        sizes = [(int(spaced), text_columns(atom)) for spaced, atom in atoms]
        fewest = len(exports_module._line_starts(sizes, limit))
        widest_atom = max(size for _, size in sizes)
        narrowest = next(
            w for w in range(widest_atom, limit + 1) if len(exports_module._line_starts(sizes, w)) == fewest
        )
        lines = wrap_line(text, limit)
        assert len(lines) == fewest
        assert max(text_columns(line) for line in lines) <= narrowest


def _export(account: str) -> str | bytes:
    return render_in_turn(account, _with_speakers(), "txt", CONTEXT)


def test_one_account_runs_one_export_at_a_time_and_leaves_room_for_the_others(monkeypatch):
    started, release = threading.Semaphore(0), threading.Event()

    def slow(transcript, *_args):
        if transcript is None:
            started.release()
            release.wait(5)
        return "done"

    monkeypatch.setattr(exports_module, "render", slow)
    results = []
    threads = [
        threading.Thread(target=lambda: results.append(render_in_turn("alice", None, "txt", CONTEXT)), daemon=True)
        for _ in range(exports_module._MAX_ACCOUNT_EXPORTS)
    ]
    for thread in threads:
        thread.start()
    try:
        assert started.acquire(timeout=5)
        deadline = time.monotonic() + 5
        while len(exports_module._turns._waiting) < len(threads) - 1:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert not started.acquire(timeout=0.1)
        with pytest.raises(ExportBusy, match="這個帳號同時匯出的份數太多"):
            _export("alice")
        bob = threading.Thread(target=lambda: results.append(_export("bob")), daemon=True)
        bob.start()
        bob.join(3)
        assert results == ["done"]
    finally:
        release.set()
        for thread in threads:
            thread.join(5)
    assert results == ["done"] * (len(threads) + 1)
    assert not exports_module._turns._waiting
    assert not exports_module._turns._running


def test_a_failed_export_gives_its_place_back(monkeypatch):
    def broken(*_args):
        raise ValueError("壞掉的逐字稿")

    with monkeypatch.context() as patched:
        patched.setattr(exports_module, "render", broken)
        for _ in range(exports_module._MAX_ACCOUNT_EXPORTS + 1):
            with pytest.raises(ValueError, match="壞掉的逐字稿"):
                _export("alice")
    assert _export("alice") == render(_with_speakers(), "txt", CONTEXT)


def test_only_a_few_exports_run_and_wait_at_the_same_time(monkeypatch):
    started, release = threading.Semaphore(0), threading.Event()
    running, most = [], []

    def slow(*_args):
        running.append(1)
        most.append(len(running))
        started.release()
        release.wait(5)
        running.pop()
        return "done"

    monkeypatch.setattr(exports_module, "render", slow)
    admitted = exports_module._MAX_RUNNING_EXPORTS + exports_module._MAX_WAITING_EXPORTS
    results = []
    threads = [
        threading.Thread(target=lambda user=user: results.append(_export(f"user{user}")), daemon=True)
        for user in range(admitted)
    ]
    for thread in threads:
        thread.start()
    try:
        for _ in range(exports_module._MAX_RUNNING_EXPORTS):
            assert started.acquire(timeout=5)
        deadline = time.monotonic() + 5
        while len(exports_module._turns._waiting) < exports_module._MAX_WAITING_EXPORTS:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        with pytest.raises(ExportBusy, match="請稍後再試"):
            _export("another")
    finally:
        release.set()
        for thread in threads:
            thread.join(5)
    assert results == ["done"] * admitted
    assert max(most) == exports_module._MAX_RUNNING_EXPORTS
    assert _export("another") == "done"


@pytest.mark.parametrize("fmt", ["txt", "srt", "vtt", "ass", "md", "docx", "json"])
def test_exports_look_up_each_speaker_name_once(monkeypatch, fmt):
    def refuse(self, speaker_id):
        raise AssertionError("逐段搜尋說話者清單")

    monkeypatch.setattr(Transcript, "speaker_name", refuse)
    assert render(_with_speakers(), fmt, CONTEXT)
