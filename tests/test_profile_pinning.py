"""Degree, major and language requirements always see the matching profile section."""
from types import SimpleNamespace

import pytest

from cn_job_agent.agents.matching import PgRetriever


def chunk(section_id, section):
    return {"chunk_id": section_id + "-0", "section_id": section_id, "project": "个人基本信息（自述事实）",
            "section": section, "source": "experiences/profile.md", "line_start": 1, "line_end": 5,
            "char_start": 0, "char_end": 10, "text": section, "parent_text": section,
            "search_keywords": "", "evidence": ""}


CHUNKS = [chunk("s1", "学历 Education"), chunk("s2", "语言能力 Language Proficiency"),
          chunk("s3", "办公软件 Microsoft 365 and Office Productivity")]


def rank_sections(chunks, scores, top_k):
    return [{**c, "text": c["parent_text"], "score": 0.0} for c in chunks][:top_k]


MODULE = SimpleNamespace(rank_sections=rank_sections,
                         ExperienceRetriever=SimpleNamespace(basic_profile_candidates=lambda shim, query: []))


def retriever():
    r = PgRetriever("postgresql://unused", None, MODULE)
    r._profile_chunks = CHUNKS
    return r


@pytest.mark.parametrize("query, sections", [
    ("具备本科及以上学历", ["s1"]),
    ("计算机等相关专业", ["s1"]),
    ("英语四级425分以上", ["s2"]),
    ("CET-4及以上", ["s2"]),
    ("2027届本科及以上学历，英语良好", ["s1", "s2"]),
    ("熟悉 Python 编程", []),
])
def test_profile_sections_are_pinned(query, sections):
    assert [r["section_id"] for r in retriever().basic_profile_candidates(query)] == sections
