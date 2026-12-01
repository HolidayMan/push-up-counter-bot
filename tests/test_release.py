import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"


@unittest.skipUnless(
    (DEPLOY / "receive-release.sh").is_file(), "requires the source checkout"
)
class ReleaseTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.origin = self.base / "origin"
        self.app = self.base / "app"
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.calls = self.base / "docker-calls"
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}")
        self.env.update(
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="Release Test",
            GIT_AUTHOR_EMAIL="release@example.invalid",
            GIT_COMMITTER_NAME="Release Test",
            GIT_COMMITTER_EMAIL="release@example.invalid",
            DOCKER_CALLS=str(self.calls),
            DOCKER_EXISTING="",
            DOCKER_BROKEN_CHECKS="",
            DOCKER_UNHEALTHY="",
        )
        self.git(self.base, "init", "-q", "-b", "main", str(self.origin))
        self.git(self.origin, "commit", "-qm", "First release", "--allow-empty")
        self.first = self.git(self.origin, "rev-parse", "HEAD")
        self.git(self.origin, "tag", "v1")
        self.git(self.origin, "commit", "-qm", "Second release", "--allow-empty")
        self.second = self.git(self.origin, "rev-parse", "HEAD")
        self.git(self.origin, "tag", "-am", "Second release", "v2")
        self.git(self.origin, "checkout", "-qb", "unmerged", self.first)
        self.git(self.origin, "commit", "-qm", "Unmerged release", "--allow-empty")
        self.git(self.origin, "tag", "v3")
        self.git(self.origin, "checkout", "-q", "main")
        self.git(self.base, "clone", "-q", "--no-tags", str(self.origin), str(self.app))
        self.git(self.app, "checkout", "-q", "--detach", self.first)
        self.running = self.base / "running-revision"
        self.running.write_text(self.first + "\n")
        self.receiver = self.bin / "receiver"
        update = self.bin / "update"
        self.write_script(
            update,
            (DEPLOY / "update.sh")
            .read_text()
            .replace("/opt/push-up-counter-bot", shlex.quote(str(self.base))),
        )
        self.write_script(
            self.receiver,
            (DEPLOY / "receive-release.sh")
            .read_text()
            .replace("/opt/push-up-counter-bot", shlex.quote(str(self.base)))
            .replace("/usr/local/sbin/pushup-counter-update", shlex.quote(str(update))),
        )
        self.write_script(self.bin / "flock", '#!/bin/sh\n[ "$1" = 9 ]\n')
        self.write_script(
            self.bin / "docker",
            """#!/bin/sh
printf '%s %s\\n' "${BOT_REVISION:-}" "$*" >> "$DOCKER_CALLS"
case "$*" in
    "image inspect "*) [ "${3##*:}" = "$DOCKER_EXISTING" ] ;;
    "compose "*"run "*) [ "$BOT_REVISION" != "$DOCKER_BROKEN_CHECKS" ] ;;
    "compose "*"up "*"bot") [ "$BOT_REVISION" != "$DOCKER_UNHEALTHY" ] ;;
    *) exit 0 ;;
esac
""",
        )

    def git(self, cwd, *args):
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def release(self, request):
        return subprocess.run(
            [self.receiver],
            input=request + "\n",
            env=self.env,
            capture_output=True,
            text=True,
        )

    @staticmethod
    def write_script(path, content):
        path.write_text(content)
        path.chmod(0o700)

    def assert_running(self, revision):
        self.assertEqual(self.running.read_text().strip(), revision)
        self.assertEqual(self.git(self.app, "rev-parse", "HEAD"), revision)

    def test_auto_deploys_the_tested_head_from_annotated_tag(self):
        result = self.release(f"auto v2 {self.second}")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_running(self.second)
        self.assertIn("build bot", self.calls.read_text())

    def test_auto_skips_stale_head_even_with_matching_tag(self):
        result = self.release(f"auto v1 {self.first}")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_running(self.first)
        self.assertFalse(self.calls.exists())

    def test_manual_rollback_reuses_built_image(self):
        self.git(self.app, "checkout", "-q", "--detach", self.second)
        self.running.write_text(self.second + "\n")
        self.env["DOCKER_EXISTING"] = self.first
        result = self.release("manual v1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_running(self.first)
        calls = self.calls.read_text()
        self.assertIn(f"image inspect push-up-counter-bot:{self.first}", calls)
        self.assertNotIn("build bot", calls)

    def test_invalid_requests_never_touch_the_checkout_or_docker(self):
        for request in (
            f"auto v1 {self.second}",
            f"auto v9 {self.second}",
            "manual v3",
            "manual v9",
            "manual main",
            "manual v01",
            "manual v1 extra",
            "auto v2 malformed-sha",
        ):
            with self.subTest(request=request):
                result = self.release(request)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assert_running(self.first)
                self.assertFalse(self.calls.exists())

    def test_unhealthy_candidate_restores_healthy_revision(self):
        self.env["DOCKER_UNHEALTHY"] = self.second
        result = self.release(f"auto v2 {self.second}")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assert_running(self.first)
        deploy_calls = [
            call
            for call in self.calls.read_text().splitlines()
            if " up " in call and call.endswith(" bot")
        ]
        self.assertEqual(
            [call.split()[0] for call in deploy_calls], [self.second, self.first]
        )

    def test_candidate_check_failure_restores_checkout_without_restarting_bot(self):
        self.env["DOCKER_BROKEN_CHECKS"] = self.second
        result = self.release(f"auto v2 {self.second}")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assert_running(self.first)
        self.assertNotIn(" up -d --no-build", self.calls.read_text())
