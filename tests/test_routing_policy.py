from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class RoutingPolicyTests(unittest.TestCase):
    def read(self, relative):
        return (ROOT / relative).read_text(encoding='utf-8')

    def test_router_optimizes_end_to_end_task_speed(self):
        skill = self.read('SKILL.md')
        self.assertIn('fastest reliable path', skill)
        self.assertIn('end-to-end completion time', skill)
        self.assertNotIn('Interface-first beats clicking', skill)

    def test_router_distinguishes_bulk_data_from_one_off_ui_actions(self):
        skill = self.read('SKILL.md')
        self.assertIn('one-off UI action', skill)
        self.assertIn('Do not reverse-engineer an endpoint', skill)
        self.assertIn('single process', skill)

    def test_webcli_is_an_option_not_the_default(self):
        guide = self.read('references/webcli.md')
        readme = self.read('README.md')
        self.assertNotIn('This is the default choice', guide)
        self.assertNotIn('核心思路：**能用接口就用接口**', readme)
        self.assertIn('按任务选择最快且可靠的路径', readme)

    def test_acceptance_scenarios_cover_speed_tradeoffs(self):
        scenarios = self.read('docs/routing-scenarios.md').lower()
        self.assertIn('one-off', scenarios)
        self.assertIn('startup', scenarios)
        self.assertIn('fastest verified', scenarios)


if __name__ == '__main__':
    unittest.main()
