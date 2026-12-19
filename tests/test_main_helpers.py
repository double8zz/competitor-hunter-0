import pytest

from src.main import extract_product_name
from src.agents.summary_agent import _safe_filename_part


@pytest.mark.parametrize("query, expected", [
    ("帮我对比一下DeepSeek和Kimi", "DeepSeek和Kimi"),
    ("对比讯飞星火", "讯飞星火"),
    ("分析豆包大模型", "豆包大模型"),
    ("调研 ChatGPT 的定价", "ChatGPT"),
    ("了解一下 DeepSeek 的能力和价格", "DeepSeek"),
    ("帮我看看比亚迪", "比亚迪"),
    ("对比一下 Kimi 和通义千问", "Kimi 和通义千问"),
])
def test_extract_product_name(query, expected):
    assert extract_product_name(query) == expected


def test_safe_filename_part():
    assert _safe_filename_part("DeepSeek和Kimi") == "DeepSeek和Kimi"
    assert _safe_filename_part("  DeepSeek / Kimi: 对比? ") == "DeepSeek_Kimi_对比"
    assert _safe_filename_part("", "competitor_analysis") == "competitor_analysis"
