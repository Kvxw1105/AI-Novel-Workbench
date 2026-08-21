from __future__ import annotations

import json

SAMPLE_OUTLINE = """# 烬海回声：书级大纲
前提：一艘失踪三年的科考船突然向港口发送只属于一名调查员的私人记忆。
- 角色：沈砚：调查员：追查船只失踪真相的港口调查员
- 角色：林见鹿：生物学家：科考船幸存成员
- 规则：近未来科技设定，潮汐信号服从已知物理规律
- 规则：悬疑节奏，每章结尾保留一个未解钩子
## 第一章 陌生的呼叫
## 第二章 记忆错位
## 第三章 沉船坐标
"""


def normalize(source_text: str, source_format: str = "markdown") -> dict:
    from novel_workbench.service import DeterministicModelAdapter

    raw = DeterministicModelAdapter().normalize_outline(
        source_text=source_text, source_format=source_format
    )
    return json.loads(raw)


def normalize_raw(source_text: str, source_format: str = "markdown") -> str:
    from novel_workbench.service import DeterministicModelAdapter

    return DeterministicModelAdapter().normalize_outline(
        source_text=source_text, source_format=source_format
    )


def test_normalize_outline_is_deterministic_and_has_all_fields():
    first_raw = normalize_raw(SAMPLE_OUTLINE)
    second_raw = normalize_raw(SAMPLE_OUTLINE)

    # Same input always yields byte-identical JSON text.
    assert first_raw == second_raw
    parsed = json.loads(first_raw)
    assert set(parsed) == {"premise", "characters", "world_rules", "chapter_plans"}


def test_normalize_outline_parses_benchmark_sample():
    parsed = normalize(SAMPLE_OUTLINE)

    assert parsed["premise"] == "一艘失踪三年的科考船突然向港口发送只属于一名调查员的私人记忆。"
    assert parsed["characters"] == [
        {
            "name": "沈砚",
            "role": "调查员",
            "summary": "追查船只失踪真相的港口调查员",
        },
        {"name": "林见鹿", "role": "生物学家", "summary": "科考船幸存成员"},
    ]
    assert parsed["world_rules"] == [
        "规则：近未来科技设定，潮汐信号服从已知物理规律",
        "规则：悬疑节奏，每章结尾保留一个未解钩子",
    ]
    assert parsed["chapter_plans"] == [
        {"number": 1, "title": "陌生的呼叫", "summary": ""},
        {"number": 2, "title": "记忆错位", "summary": ""},
        {"number": 3, "title": "沉船坐标", "summary": ""},
    ]


def test_normalize_without_premise_line_uses_first_nonempty_line():
    parsed = normalize("第一行就是书名\n\n- 角色：沈砚：调查员\n## 第一章 开局")

    assert parsed["premise"] == "第一行就是书名"
    assert parsed["characters"] == [{"name": "沈砚", "role": "调查员", "summary": ""}]
    assert parsed["chapter_plans"] == [{"number": 1, "title": "开局", "summary": ""}]


def test_normalize_accepts_plain_text_format_arabic_and_chapter_keyword():
    source = (
        "前提：纯文本大纲。\n"
        "- 人物：林见鹿：生物学家\n"
        "第 12 章 回声\n"
        "Chapter 9 坐标\n"
        "# 第一章 陌生呼叫\n"
    )
    parsed = normalize(source, source_format="plain_text")

    assert parsed["premise"] == "纯文本大纲。"
    assert parsed["characters"] == [{"name": "林见鹿", "role": "生物学家", "summary": ""}]
    numbers = [plan["number"] for plan in parsed["chapter_plans"]]
    assert numbers == [12, 9, 1]
    assert [plan["title"] for plan in parsed["chapter_plans"]] == ["回声", "坐标", "陌生呼叫"]


def test_normalize_converts_chinese_numerals_up_to_hundreds():
    source = "\n".join(
        [
            "## 第一章 A",
            "## 第十章 B",
            "## 第十二章 C",
            "## 第一百章 D",
            "## 第52章 E",
        ]
    )
    parsed = normalize(source)

    assert [plan["number"] for plan in parsed["chapter_plans"]] == [1, 10, 12, 100, 52]