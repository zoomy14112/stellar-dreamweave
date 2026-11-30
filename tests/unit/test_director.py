from __future__ import annotations

import unittest

from studio.agents.director import DirectorAgent
from studio.contracts import Bible
from studio.params import ProjectParams
from studio.skills_loader import load_all_skills


class DirectorCompletenessTests(unittest.TestCase):
    def test_preview_tier_does_not_truncate_script(self) -> None:
        manuscript = "\n\n".join(
            f"第{i}段：沈砚说：“这是第{i}段。”阿棠说：“我知道。”"
            for i in range(1, 13)
        )
        bible = Bible(
            title="完整小说",
            genre=["测试"],
            world={},
            characters=[
                {"id": "CH-001", "name": "沈砚", "appearance": {"hair": "黑发"}, "voice": {"voice_id": "claire"}},
                {"id": "CH-002", "name": "阿棠", "appearance": {"hair": "低髻"}, "voice": {"voice_id": "alex"}},
            ],
            style={"label": "测试"},
            outline={},
        )
        script = DirectorAgent(
            load_all_skills()["direct"],
            bible,
            backend=None,
            params=ProjectParams(),
            use_llm=False,
        ).build_script(manuscript, tier="preview")
        self.assertGreaterEqual(len(script["scenes"]), 4)
        self.assertEqual(script["scenes"][-1]["steps"][-1]["type"], "end")
        self.assertEqual(script["meta"]["source_chars"], len(manuscript))


if __name__ == "__main__":
    unittest.main()
