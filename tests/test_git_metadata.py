"""Real temporary Git repositories, including a consuming repo with a submodule."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import git_metadata


def git(directory, *arguments):
    return subprocess.check_output(['git', '-C', str(directory), *arguments],
                                   text=True, stderr=subprocess.PIPE).strip()


def repository(path):
    path.mkdir()
    git(path, 'init')
    git(path, 'config', 'user.email', 'test@example.invalid')
    git(path, 'config', 'user.name', 'Metadata test')
    (path / 'app.c').write_text('/* firmware */\n')
    (path / '.gitignore').write_text('build/\n')
    git(path, 'add', '.')
    git(path, 'commit', '-m', 'Initial firmware')
    return path


class MetadataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.repo = repository(self.directory / 'firmware')

    def test_clean_revision_full_manifest_and_no_timestamps(self):
        head = git(self.repo, 'rev-parse', 'HEAD')
        directory = self.repo / 'build'
        header, manifest = directory / 'fw_build_metadata.h', directory / 'build-manifest.json'
        value = git_metadata.generate(self.repo, header, manifest)
        self.assertEqual(value, {'revision': head, 'short_revision': head[:8],
                                 'dirty': False, 'source': 'git'})
        self.assertIn(f'0x{head[:8]}U', header.read_text())
        self.assertEqual(json.loads(manifest.read_text()), value)
        before = header.stat().st_mtime_ns, manifest.stat().st_mtime_ns
        git_metadata.generate(self.repo, header, manifest)
        self.assertEqual(before, (header.stat().st_mtime_ns, manifest.stat().st_mtime_ns))
        self.assertEqual(git_metadata.metadata(self.repo), value)

    def test_tracked_staged_and_untracked_cleanliness(self):
        (self.repo / 'untracked').write_text('Not an input\n')
        self.assertFalse(git_metadata.metadata(self.repo)['dirty'])
        (self.repo / 'app.c').write_text('/* changed */\n')
        self.assertTrue(git_metadata.metadata(self.repo)['dirty'])
        git(self.repo, 'add', 'app.c')
        self.assertTrue(git_metadata.metadata(self.repo)['dirty'])
        git(self.repo, 'commit', '-m', 'Changed firmware')
        self.assertFalse(git_metadata.metadata(self.repo)['dirty'])

    def add_submodule(self):
        library = repository(self.directory / 'updater')
        git(self.repo, '-c', 'protocol.file.allow=always', 'submodule', 'add',
            str(library), 'third_party/can-fw-update')
        git(self.repo, 'commit', '-am', 'Pin updater dependency')
        submodule = self.repo / 'third_party/can-fw-update'
        git(submodule, 'config', 'user.email', 'test@example.invalid')
        git(submodule, 'config', 'user.name', 'Metadata test')
        return submodule

    def test_consuming_repository_not_dependency_revision(self):
        dependency = self.add_submodule()
        project = self.repo / 'application'
        project.mkdir()
        identity = git_metadata.metadata(project)
        self.assertEqual(identity['revision'], git(self.repo, 'rev-parse', 'HEAD'))
        self.assertNotEqual(identity['revision'], git(dependency, 'rev-parse', 'HEAD'))
        self.assertFalse(identity['dirty'])

    def test_make_defaults_to_consuming_project_and_refreshes_on_new_commit(self):
        self.add_submodule()
        project = self.repo / 'application'
        project.mkdir()
        (project / 'Makefile').write_text(
            f'UPDATER_DIR := {ROOT}\ninclude $(UPDATER_DIR)/mspm0/freertos.mk\n')
        directory = self.repo / 'build'
        header = directory / 'fw_build_metadata.h'

        def generate():
            subprocess.run(['make', '-C', str(project), f'BUILD_DIR={directory}', str(header)],
                           check=True, capture_output=True, text=True)
            return json.loads((directory / 'build-manifest.json').read_text())

        original = generate()
        self.assertEqual(original['revision'], git(self.repo, 'rev-parse', 'HEAD'))
        self.assertFalse(original['dirty'])
        before = header.stat().st_mtime_ns
        self.assertEqual(generate(), original)
        self.assertEqual(header.stat().st_mtime_ns, before)
        (self.repo / 'app.c').write_text('/* new firmware revision */\n')
        self.assertTrue(generate()['dirty'])
        git(self.repo, 'commit', '-am', 'Application update')
        fresh = generate()
        self.assertEqual(fresh['revision'], git(self.repo, 'rev-parse', 'HEAD'))
        self.assertNotEqual(fresh['revision'], original['revision'])
        self.assertFalse(fresh['dirty'])

    def test_submodule_tracked_changes_cannot_be_hidden_by_git_config(self):
        submodule = self.add_submodule()
        git(self.repo, 'config', 'diff.ignoreSubmodules', 'all')
        git(self.repo, 'config', 'submodule.third_party/can-fw-update.ignore', 'all')
        (submodule / 'app.c').write_text('/* dirty updater */\n')
        self.assertTrue(git_metadata.metadata(self.repo)['dirty'])

    def test_submodule_commit_and_staged_gitlink_are_dirty(self):
        submodule = self.add_submodule()
        (submodule / 'app.c').write_text('/* updater revision */\n')
        git(submodule, 'commit', '-am', 'Update library')
        self.assertTrue(git_metadata.metadata(self.repo)['dirty'])
        git(self.repo, 'add', 'third_party/can-fw-update')
        self.assertTrue(git_metadata.metadata(self.repo)['dirty'])
        git(self.repo, 'commit', '-m', 'Pin new updater')
        self.assertFalse(git_metadata.metadata(self.repo)['dirty'])

    def test_submodule_untracked_state_is_visible(self):
        submodule = self.add_submodule()
        (submodule / 'untracked').write_text('Untracked dependency input\n')
        self.assertTrue(git_metadata.metadata(self.repo)['dirty'])

    def test_no_git_requires_explicit_full_revision_override(self):
        with self.assertRaisesRegex(ValueError, 'Git metadata unavailable'):
            git_metadata.metadata(self.directory)
        full = '01234567' + 'a' * 32
        value = git_metadata.metadata(self.directory, revision=full)
        self.assertEqual((value['revision'], value['short_revision'], value['dirty']),
                         (full, '01234567', True))
        self.assertFalse(git_metadata.metadata(self.directory, full, dirty=0)['dirty'])
        for bad in ('01234567', 'x' * 40, 'a' * 39, 'a' * 41):
            with self.assertRaisesRegex(ValueError, 'full 40- or 64-digit'):
                git_metadata.metadata(self.directory, bad)

    def test_revision_override_and_git_sha256_conversion(self):
        full = '89ABCDEF' + '0' * 56
        identity = git_metadata.metadata(self.repo, full, dirty=1)
        self.assertEqual(identity['revision'], full.lower())
        self.assertEqual(identity['short_revision'], '89abcdef')
        self.assertEqual(identity['source'], 'override')
        with self.assertRaisesRegex(ValueError, 'Dirty override'):
            git_metadata.metadata(self.repo, full, dirty=2)


if __name__ == '__main__':
    unittest.main()
