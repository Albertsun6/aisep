"""README.md「工具清单与画像」的数量与名单和 server.listed() 一致（防漂移）。"""
import re

import pytest

from conftest import ROOT
from aisep import server as S


@pytest.mark.parametrize("profile", sorted(S.PROFILES))
def test_readme_tool_table_matches_listed(profile):
    with open(f"{ROOT}/README.md", encoding="utf-8") as f:
        rows = re.findall(rf"^\| `{profile}`[^|]*\|[^|]*\|([^|]*)\|$", f.read(), re.M)
    assert len(rows) == 1, f"README 里 {profile} 画像应恰有一行：{rows}"
    listed = S.listed(profile)
    counts = [int(n) for n in re.findall(r"(\d+) 个", rows[0])]
    assert counts == [len(listed)], f"README 写 {counts} 个，listed({profile!r}) 有 {len(listed)} 个"
    names = re.findall(r"`([a-z]+(?:_[a-z]+)+)`", rows[0])
    assert sorted(names) == ([] if profile == "all" else sorted(listed))  # `all` 行只写数量
