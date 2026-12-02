import tempfile
import unittest
from pathlib import Path
from scholarly_access_agent.installer import SOURCE as SKILL_SOURCE, install
class InstallTests(unittest.TestCase):
    def test_installs_references_and_local_hint(self):
        with tempfile.TemporaryDirectory() as root:
            target=Path(root)/'skill'
            install(target,Path('/opt/test/bin/scholarly-access-agent'))
            self.assertTrue((target/'SKILL.md').is_file())
            self.assertTrue((target/'references/dft-mlip.md').is_file())
            self.assertIn(str(Path('/opt/test/bin/scholarly-access-agent')),(target/'references/local-runtime.md').read_text())
            references = sorted(p.name for p in (SKILL_SOURCE/'references').glob('*.md'))
            self.assertIn('publisher-routes.md', references)
            # SKILL + every reference shipped in the repo + the generated local-runtime hint
            self.assertEqual(len(list(target.rglob('*.md'))), 1 + len(references) + 1)

    def test_installs_topic_scout_and_pilot_skills(self):
        from scholarly_access_agent.installer import SKILLS, SKILLS_DIR
        self.assertIn('research-topic-scout', SKILLS)
        self.assertIn('research-pilot', SKILLS)
        with tempfile.TemporaryDirectory() as root:
            scout = Path(root) / 'research-topic-scout'
            install(scout, Path('/opt/test/bin/scholarly-access-agent'), SKILLS_DIR / 'research-topic-scout')
            self.assertTrue((scout / 'references/novelty-check.md').is_file())
            self.assertTrue((scout / 'references/question-card.md').is_file())
            pilot = Path(root) / 'research-pilot'
            install(pilot, Path('/opt/test/bin/scholarly-access-agent'), SKILLS_DIR / 'research-pilot')
            for rel in ('worker.md', 'playbooks/status.md', 'playbooks/topics.md', 'playbooks/lineage.md',
                        'playbooks/novelty.md', 'playbooks/calculation.md', 'references/cost.md'):
                self.assertTrue((pilot / rel).is_file(), rel)

    def test_skill_links_resolve(self):
        import re
        from scholarly_access_agent.installer import SKILLS, SKILLS_DIR
        for name in SKILLS:
            for md in (SKILLS_DIR / name).rglob('*.md'):
                for target in re.findall(r'\]\(((?!https?:)[^)#\s]+\.md)\)', md.read_text(encoding='utf-8')):
                    self.assertTrue((md.parent / target).is_file(), f'{md}: {target}')

    def test_installs_research_lineage_skill(self):
        from scholarly_access_agent.installer import SKILLS_DIR
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / 'research-lineage'
            install(target, Path('/opt/test/bin/scholarly-access-agent'), SKILLS_DIR / 'research-lineage')
            self.assertTrue((target / 'SKILL.md').is_file())
            self.assertTrue((target / 'references/lineage-json.md').is_file())
            self.assertTrue((target / 'examples/les/lineage.json').is_file())
            self.assertIn(str(Path('/opt/test/bin/scholarly-access-agent')), (target / 'references/local-runtime.md').read_text())


def _load_install_all():
    import importlib.util
    path = Path(__file__).resolve().parents[1] / 'scripts' / 'install_all.py'
    spec = importlib.util.spec_from_file_location('install_all_under_test', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ReadCubePatchTests(unittest.TestCase):
    def setUp(self):
        from types import SimpleNamespace
        self.mod = _load_install_all()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.patches = root / 'patches'
        self.patches.mkdir()
        for name in ('0002-second.patch', '0001-first.patch'):  # created out of order
            (self.patches / name).write_text('x', encoding='utf-8')
        (self.patches / 'notes.txt').write_text('not a patch', encoding='utf-8')
        self.mod.PATCH_DIR = self.patches
        self.mod.STATUS.clear()
        self.args = SimpleNamespace(root=root, readcube=True, update=False, non_interactive=True)
        self.rc = root / 'readcube-mcp'
        self.calls = []
        self.apply_rc = {}      # patch name -> returncode of the real apply
        self.already = set()    # patch names whose --reverse --check succeeds

    def fake_run(self, cmd, *, check=True, cwd=None, capture=False):
        from types import SimpleNamespace
        cmd = [str(c) for c in cmd]
        self.calls.append(cmd)
        if cmd[1] == 'clone':
            (self.rc / '.git').mkdir(parents=True)
            (self.rc / 'readcube.example.toml').write_text('dry_run = true\n', encoding='utf-8')
        returncode = 0
        if cmd[:2] == ['git', 'apply']:
            returncode = self.apply_rc.get(Path(cmd[-1]).name, 0)
        return SimpleNamespace(returncode=returncode, stdout='', stderr='')

    def fake_quiet_ok(self, cmd, cwd=None):
        cmd = [str(c) for c in cmd]
        if cmd[:2] == ['git', 'apply']:
            if '--reverse' in cmd:
                return Path(cmd[-1]).name in self.already
            return True  # --check
        return True

    def setup(self):
        self.mod.run = self.fake_run
        self.mod.quiet_ok = self.fake_quiet_ok
        return self.mod.setup_readcube(self.args, 'uv')

    def applies(self):
        return [Path(c[-1]).name for c in self.calls
                if c[:2] == ['git', 'apply'] and '--check' not in c]

    def test_patches_applied_after_checkout(self):
        self.assertEqual(self.setup(), self.rc)
        self.assertEqual(self.applies(), ['0001-first.patch', '0002-second.patch'])
        checkout = next(i for i, c in enumerate(self.calls) if 'checkout' in c)
        first_apply = next(i for i, c in enumerate(self.calls) if c[:2] == ['git', 'apply'])
        self.assertLess(checkout, first_apply)
        flags = next(c for c in self.calls if c[:2] == ['git', 'apply'])
        self.assertIn('--whitespace=nowarn', flags)
        self.assertNotIn('readcube', self.mod.STATUS)

    def test_already_applied_patch_is_skipped(self):
        self.already = {'0001-first.patch'}
        self.setup()
        self.assertEqual(self.applies(), ['0002-second.patch'])

    def test_patch_failure_warns_and_continues(self):
        self.apply_rc = {'0001-first.patch': 1}
        self.assertEqual(self.setup(), self.rc)
        self.assertEqual(self.applies(), ['0001-first.patch', '0002-second.patch'])
        self.assertIn('0001-first.patch', self.mod.STATUS['readcube'])

    def test_patch_that_does_not_check_is_not_applied(self):
        real = self.fake_quiet_ok
        self.fake_quiet_ok = lambda cmd, cwd=None: (
            False if '--check' in map(str, cmd) and '--reverse' not in map(str, cmd)
            and Path(str(cmd[-1])).name == '0002-second.patch' else real(cmd, cwd))
        self.assertEqual(self.setup(), self.rc)
        self.assertEqual(self.applies(), ['0001-first.patch'])
        self.assertIn('0002-second.patch', self.mod.STATUS['readcube'])

    def test_patch_failure_survives_the_session_status(self):
        self.apply_rc = {'0001-first.patch': 1}
        self.setup()
        self.mod.set_readcube_status('OK')
        self.assertIn('OK', self.mod.STATUS['readcube'])
        self.assertIn('0001-first.patch', self.mod.STATUS['readcube'])

    def test_rating_is_optional_for_filing(self):
        self.assertNotIn('set_rating', self.mod.READCUBE_NEEDED)
        self.assertEqual(self.mod.READCUBE_NEEDED,
                         ('list_collections', 'import_identifier', 'create_list', 'add_to_list'))
        self.assertIn('set_rating', self.mod.READCUBE_OPTIONAL)

    def test_shipped_patch_is_present(self):
        shipped = Path(__file__).resolve().parents[1] / 'patches' / 'readcube-mcp'
        self.assertTrue((shipped / '0001-set-rating.patch').is_file())


class ReadCubeRatingVerifyTests(unittest.TestCase):
    def setUp(self):
        from types import SimpleNamespace
        self.mod = _load_install_all()
        self.mod.STATUS.clear()
        self.mod.PATCH_FAILED.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.rc = Path(self.tmp.name)
        (self.rc / 'scripts').mkdir()
        (self.rc / 'scripts' / 'verify_rating.py').write_text('', encoding='utf-8')
        self.args = SimpleNamespace(non_interactive=False)
        self.mod.ask = lambda question, args: True
        self.mod.quiet_ok = lambda cmd, cwd=None: True
        self.verified = set(self.mod.READCUBE_NEEDED)
        self.calls = []
        self.mod.run = self.fake_run

    def fake_run(self, cmd, *, check=True, cwd=None, capture=False):
        import json
        from types import SimpleNamespace
        cmd = [str(c) for c in cmd]
        self.calls.append(cmd)
        out = ''
        if capture:
            out = json.dumps({op: 'VERIFIED' if op in self.verified else 'UNVERIFIED'
                              for op in cmd[3:]})
        if len(cmd) > 1 and cmd[1].endswith('verify_rating.py') and self.rating_works:
            self.verified.add('set_rating')
        return SimpleNamespace(returncode=0, stdout=out, stderr='')

    rating_works = True

    def scripts_run(self):
        return [Path(c[1]).name for c in self.calls if len(c) > 1 and c[1].endswith('.py')]

    def test_unverified_rating_runs_verify_rating_with_the_same_arguments(self):
        self.mod.setup_readcube_session(self.args, self.rc)
        self.assertEqual(self.scripts_run(), ['verify_rating.py'])
        rating = next(c for c in self.calls if c[1].endswith('verify_rating.py'))
        self.assertEqual(rating[2], '--config')
        self.assertIn('--execute', rating)
        name = rating[rating.index('--test-collection') + 1]
        self.assertEqual(rating[rating.index('--authorized-test-collection') + 1], name)
        self.assertEqual(self.mod.STATUS['readcube'], 'OK')

    def test_unverified_rating_does_not_block_filing(self):
        self.rating_works = False
        self.mod.setup_readcube_session(self.args, self.rc)
        self.assertEqual(self.mod.STATUS['readcube'], 'OK')

    def test_verified_rating_is_not_rechecked(self):
        self.verified.add('set_rating')
        self.mod.setup_readcube_session(self.args, self.rc)
        self.assertEqual(self.scripts_run(), [])

    def test_no_rating_check_when_the_patch_script_is_absent(self):
        (self.rc / 'scripts' / 'verify_rating.py').unlink()
        self.mod.setup_readcube_session(self.args, self.rc)
        self.assertEqual(self.scripts_run(), [])
        self.assertEqual(self.mod.STATUS['readcube'], 'OK')
