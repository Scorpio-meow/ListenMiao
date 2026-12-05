from app.segmentation import Word, chunk_segments, split_sentences


def _chars(text: str, start: float, step: float) -> list[Word]:
    return [
        Word(text=ch, start=round(start + i * step, 3), end=round(start + (i + 1) * step, 3))
        for i, ch in enumerate(text)
    ]


def test_splits_at_sentence_punctuation():
    words = _chars("今天天氣很好", 0.0, 0.2) + [Word("。", 1.2, 1.25)] + _chars("我們去公園吧", 1.5, 0.2)
    segments = split_sentences(words, "今天天氣很好。我們去公園吧", max_seconds=10, min_seconds=0.5, audio_seconds=5)
    assert [(s.text, s.start, s.end) for s in segments] == [("今天天氣很好。", 0.0, 1.25), ("我們去公園吧", 1.5, 2.7)]


def test_chunk_without_end_ends_where_the_next_chunk_starts():
    chunks = [(0.0, 26.96, "一"), (26.96, None, "二"), (56.96, -1.0, "三"), (86.96, 86.96, "四")]
    segments = chunk_segments(chunks, 100.0)
    assert [(s.start, s.end) for s in segments] == [(0.0, 26.96), (26.96, 56.96), (56.96, 86.96), (86.96, 100.0)]


def test_chunk_never_runs_past_a_neighbour_with_the_same_start_or_starts_after_the_audio():
    chunks = [(5.0, 5.0, "一"), (5.0, 8.0, "二"), (101.0, 105.0, "三"), (102.0, None, "四")]
    segments = chunk_segments(chunks, 100.0)
    assert [(s.start, s.end) for s in segments] == [(5.0, 5.0), (5.0, 8.0), (100.0, 100.0), (100.0, 100.0)]


def test_returns_none_when_words_do_not_match_reference():
    words = _chars("今天天氣", 0.0, 0.2)
    assert split_sentences(words, "明天下雨", max_seconds=10, min_seconds=1, audio_seconds=5) is None


def test_reference_whitespace_is_ignored_when_matching():
    words = _chars("你好", 0.0, 0.3)
    segments = split_sentences(words, "你 好", max_seconds=10, min_seconds=0.1, audio_seconds=5)
    assert [s.text for s in segments] == ["你好"]


def test_short_piece_is_merged_into_neighbour():
    words = [Word("嗯", 0.0, 0.2), Word("。", 0.2, 0.25)] + _chars("今天天氣很好", 0.4, 0.2)
    segments = split_sentences(words, "嗯。今天天氣很好", max_seconds=10, min_seconds=0.5, audio_seconds=5)
    assert [s.text for s in segments] == ["嗯。今天天氣很好"]


def test_word_that_absorbed_a_pause_keeps_one_typical_length():
    words = _chars("今天天氣很好", 0.0, 0.2) + [Word(" 我", 1.2, 2.6)] + _chars("們去公園吧", 2.6, 0.2)
    segments = split_sentences(words, "今天天氣很好 我們去公園吧", max_seconds=10, min_seconds=0.5, audio_seconds=5)
    assert [(s.text, s.start, s.end) for s in segments] == [("今天天氣很好", 0.0, 1.2), ("我們去公園吧", 2.4, 3.6)]


def test_first_word_of_a_new_window_is_trimmed_like_after_a_pause():
    words = _chars("今天天氣很好", 0.0, 0.2) + [Word("我", 2.0, 3.4)] + _chars("們去公園吧", 3.4, 0.2)
    segments = split_sentences(words, "今天天氣很好我們去公園吧", max_seconds=10, min_seconds=0.5, audio_seconds=5)
    assert [(s.text, s.start, s.end) for s in segments] == [("今天天氣很好", 0.0, 1.2), ("我們去公園吧", 3.2, 4.4)]


def test_word_after_a_pause_within_twice_typical_length_is_kept():
    words = _chars("今天天氣很好", 0.0, 0.2) + [Word(" 我", 1.2, 1.55)] + _chars("們去公園吧", 1.55, 0.2)
    segments = split_sentences(words, "今天天氣很好 我們去公園吧", max_seconds=10, min_seconds=0.5, audio_seconds=5)
    assert [(s.text, s.start, s.end) for s in segments] == [("今天天氣很好", 0.0, 1.2), ("我們去公園吧", 1.2, 2.55)]


def test_long_piece_is_split_under_max_seconds():
    text = "一二三四五六七八九十甲乙丙丁戊己庚辛壬癸"
    segments = split_sentences(_chars(text, 0.0, 1.0), text, max_seconds=8, min_seconds=1, audio_seconds=30)
    assert "".join(s.text for s in segments) == text
    assert all(s.end - s.start <= 8 for s in segments)
    assert len(segments) >= 3


def test_english_words_keep_spaces():
    words = [Word(" hello", 0.0, 0.4), Word(" world", 0.45, 0.9)]
    segments = split_sentences(words, " hello world", max_seconds=10, min_seconds=0.1, audio_seconds=5)
    assert [s.text for s in segments] == ["hello world"]


def test_times_are_clamped_to_audio_length():
    segments = split_sentences(_chars("你好", 0.0, 1.0), "你好", max_seconds=10, min_seconds=0.1, audio_seconds=1.5)
    assert segments[-1].end == 1.5


def test_empty_reference_gives_no_segments():
    assert split_sentences([], "", max_seconds=10, min_seconds=1, audio_seconds=5) == []


def test_no_chunks_give_no_segments():
    assert chunk_segments([], 10.0) == []


def test_chunk_starting_before_the_audio_starts_at_zero():
    segments = chunk_segments([(-0.5, 1.0, "一"), (2.0, 3.0, "二")], 10.0)
    assert [(s.start, s.end) for s in segments] == [(0.0, 1.0), (2.0, 3.0)]
