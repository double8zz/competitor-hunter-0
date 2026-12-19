from typing import get_args, get_type_hints

from src.utils.state_definition import AgentState, merge_dicts


def _reducer(field_name: str):
    """取出 AgentState 某字段 Annotated 元数据里的 reducer 函数。"""
    hints = get_type_hints(AgentState, include_extras=True)
    return get_args(hints[field_name])[1]


def test_agent_state_has_expected_fields():
    """AgentState 应只包含 messages / data / metadata 三个字段。"""
    hints = get_type_hints(AgentState, include_extras=True)
    assert set(hints.keys()) == {"messages", "data", "metadata"}


def test_merge_dicts_d2_overwrites_d1():
    """merge_dicts：d2 覆盖 d1 同名键，且不修改入参。"""
    d1 = {"a": 1, "b": 2}
    d2 = {"b": 3, "c": 4}
    assert merge_dicts(d1, d2) == {"a": 1, "b": 3, "c": 4}
    assert d1 == {"a": 1, "b": 2}
    assert d2 == {"b": 3, "c": 4}


def test_messages_reducer_concatenates():
    """messages 用 operator.add 累加。"""
    reducer = _reducer("messages")
    assert reducer([1, 2], [3, 4]) == [1, 2, 3, 4]


def test_data_reducer_merges_dicts():
    """data 用 merge_dicts 合并。"""
    reducer = _reducer("data")
    assert reducer({"a": 1}, {"b": 2}) == {"a": 1, "b": 2}
    assert reducer({"a": 1}, {"a": 2}) == {"a": 2}


def test_metadata_reducer_merges_dicts():
    """metadata 用 merge_dicts 合并。"""
    reducer = _reducer("metadata")
    assert reducer({"step": "a"}, {"step": "b"}) == {"step": "b"}
