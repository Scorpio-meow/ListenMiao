import json

import pytest

from app.glossary import MAX_REPLACEMENTS, GlossaryError, GlossaryStore, parse


def test_rules_are_applied_in_order():
    glossary = parse(
        {
            "hotwords": "  與會者有 鍾昀澔\n、廖苡蓁。 ",
            "replacements": [{"find": "鍾雲浩", "replace": "鍾昀澔"}, {"find": "廖以珍", "replace": "廖苡蓁"}],
        }
    )
    assert glossary.hotwords == "與會者有 鍾昀澔 、廖苡蓁。"
    assert glossary.apply("鍾雲浩說廖以珍會回覆") == "鍾昀澔說廖苡蓁會回覆"


def test_rules_that_change_nothing_are_dropped():
    glossary = parse({"hotwords": "", "replacements": [{"find": "OK", "replace": "OK"}]})
    assert glossary.replacements == ()


def test_replacement_may_delete_text():
    assert parse({"hotwords": "", "replacements": [{"find": "嗯", "replace": ""}]}).apply("嗯好") == "好"


@pytest.mark.parametrize(
    "data",
    [
        {"hotwords": ""},
        {"hotwords": "", "replacements": [{"find": "", "replace": "x"}]},
        {"hotwords": "", "replacements": [{"find": "a"}]},
        {"hotwords": 1, "replacements": []},
        {"hotwords": "", "replacements": [{"find": "a", "replace": "b"}] * (MAX_REPLACEMENTS + 1)},
    ],
)
def test_invalid_glossary_is_rejected(data):
    with pytest.raises(GlossaryError):
        parse(data)


def test_store_round_trips(tmp_path):
    store = GlossaryStore(tmp_path / "glossary.json")
    assert store.get().hotwords == ""
    saved = store.save(parse({"hotwords": "熱詞", "replacements": [{"find": "a", "replace": "b"}]}))
    assert store.get() == saved
    assert json.loads((tmp_path / "glossary.json").read_text(encoding="utf-8"))["hotwords"] == "熱詞"


def test_a_file_saved_with_a_byte_order_mark_is_read(tmp_path):
    path = tmp_path / "glossary.json"
    path.write_text('{"hotwords": "王小明", "replacements": []}', encoding="utf-8-sig")
    assert GlossaryStore(path).get().hotwords == "王小明"


def test_errors_from_a_broken_file_name_the_file_without_its_folder(tmp_path):
    path = tmp_path / "glossary.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(GlossaryError) as raised:
        GlossaryStore(path).get()
    assert "glossary.json" in str(raised.value)
    assert str(tmp_path) not in str(raised.value)


def test_a_file_that_cannot_be_read_is_reported_without_its_folder(tmp_path):
    path = tmp_path / "glossary.json"
    path.mkdir()
    with pytest.raises(GlossaryError) as raised:
        GlossaryStore(path).get()
    assert "glossary.json" in str(raised.value)
    assert str(tmp_path) not in str(raised.value)


def test_replacements_do_not_feed_into_each_other():
    glossary = parse(
        {"hotwords": "", "replacements": [{"find": "的", "replace": "的的"}, {"find": "的的", "replace": "的的的"}]}
    )
    assert glossary.apply("的a的") == "的的a的的"


def test_invisible_characters_are_dropped_from_terms():
    glossary = parse({"hotwords": "", "replacements": [{"find": "王\u200b小明", "replace": "王曉明\u202e"}]})
    assert glossary.to_dict()["replacements"] == [{"find": "王小明", "replace": "王曉明"}]
