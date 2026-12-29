#!/usr/bin/env python3
"""Validation tests for the homelab-harness Antigravity plugin."""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HARNESS_DIR = REPO_ROOT / "harness"
GUARD_GITOPS = HARNESS_DIR / "hooks" / "guard_gitops.py"
GUARD_SECRETS_WRITE = HARNESS_DIR / "hooks" / "guard_secrets_write.py"

SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def parse_frontmatter(text: str) -> dict[str, str]:
    if not text.startswith("---\n"):
        raise AssertionError("SKILL.md must begin with YAML frontmatter '---'")
    end_idx = text.find("\n---", 4)
    if end_idx == -1:
        raise AssertionError("SKILL.md frontmatter is missing closing '---'")
    block = text[4:end_idx]
    data: dict[str, str] = {}
    current_key: str | None = None
    buf: list[str] = []
    for line in block.splitlines():
        if re.match(r"^[a-zA-Z_][a-zA-Z0-9_-]*:", line):
            if current_key is not None:
                data[current_key] = " ".join(s.strip() for s in buf).strip()
            key, val = line.split(":", 1)
            current_key = key.strip()
            val = val.strip()
            buf = [] if val in (">-", ">", "|", "|-", "") else [val]
        elif current_key is not None:
            buf.append(line.strip())
    if current_key is not None:
        data[current_key] = " ".join(s.strip() for s in buf).strip()
    return data


def run_hook(script: Path, payload: dict) -> dict:
    proc = subprocess.run(
        ["python3", str(script)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=10,
        cwd=str(HARNESS_DIR),
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"Hook {script.name} exited {proc.returncode}; stderr={proc.stderr!r}"
        )
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise AssertionError(f"Hook {script.name} emitted invalid JSON: {proc.stdout!r}") from exc
    if result.get("decision") not in {"allow", "deny", "ask", "force_ask"}:
        raise AssertionError(f"Unexpected decision from {script.name}: {result!r}")
    return result


class TestHarnessStructure(unittest.TestCase):
    def test_plugin_manifest(self) -> None:
        manifest_path = HARNESS_DIR / "plugin.json"
        self.assertTrue(manifest_path.is_file(), "harness/plugin.json missing")
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertIsInstance(data.get("name"), str)
        self.assertTrue(data["name"].strip())

    def test_hooks_config_and_scripts(self) -> None:
        hooks_path = HARNESS_DIR / "hooks.json"
        self.assertTrue(hooks_path.is_file(), "harness/hooks.json missing")
        data = json.loads(hooks_path.read_text(encoding="utf-8"))
        self.assertIsInstance(data, dict)
        self.assertTrue(data, "hooks.json must define at least one hook")
        for hook_name, spec in data.items():
            pre_tool_use = spec.get("PreToolUse", [])
            self.assertIsInstance(pre_tool_use, list, f"{hook_name}.PreToolUse must be a list")
            for group in pre_tool_use:
                self.assertTrue(group.get("matcher"), f"{hook_name} missing matcher")
                handlers = group.get("hooks", [])
                self.assertTrue(handlers, f"{hook_name} group missing hooks list")
                for handler in handlers:
                    cmd = handler.get("command", "")
                    self.assertTrue(cmd, f"{hook_name} handler missing command")
                    for token in cmd.split():
                        if token.startswith("./"):
                            target = HARNESS_DIR / token[2:]
                            self.assertTrue(target.is_file(), f"Missing hook script: {target}")
                            mode = target.stat().st_mode
                            self.assertTrue(mode & stat.S_IXUSR, f"Hook script not executable: {target}")

    def test_agents_rules_size_and_content(self) -> None:
        rules_path = HARNESS_DIR / "rules" / "AGENTS.md"
        self.assertTrue(rules_path.is_file(), "harness/rules/AGENTS.md missing")
        raw = rules_path.read_bytes()
        self.assertGreater(len(raw.strip()), 0, "AGENTS.md must not be empty")
        self.assertLess(len(raw), 24000, "AGENTS.md must stay under 24,000 bytes")

    def test_skills_frontmatter(self) -> None:
        skills_dir = HARNESS_DIR / "skills"
        self.assertTrue(skills_dir.is_dir(), "harness/skills directory missing")
        skill_dirs = sorted(p for p in skills_dir.iterdir() if p.is_dir())
        self.assertGreaterEqual(len(skill_dirs), 1, "Expected at least one skill")
        for sdir in skill_dirs:
            skill_md = sdir / "SKILL.md"
            self.assertTrue(skill_md.is_file(), f"Missing SKILL.md in {sdir}")
            fm = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
            self.assertEqual(fm.get("name"), sdir.name, f"name must match dir {sdir.name}")
            self.assertRegex(fm["name"], SKILL_NAME_RE)
            self.assertTrue(fm.get("description"), f"description missing in {skill_md}")

    def test_mcp_wrapper_scripts(self) -> None:
        bin_dir = HARNESS_DIR / "bin"
        scripts = sorted(bin_dir.glob("*.sh"))
        self.assertGreaterEqual(len(scripts), 3, "Expected grafana, gitlab, and github MCP wrapper scripts")
        for script in scripts:
            self.assertTrue(script.stat().st_mode & stat.S_IXUSR, f"Not executable: {script}")
            res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, timeout=5)
            self.assertEqual(res.returncode, 0, f"bash -n failed for {script}: {res.stderr}")

    def test_skill_scripts(self) -> None:
        scripts = sorted(HARNESS_DIR.glob("skills/*/scripts/*.sh"))
        self.assertGreaterEqual(len(scripts), 1, "Expected at least one skill helper script")
        for script in scripts:
            self.assertTrue(script.stat().st_mode & stat.S_IXUSR, f"Not executable: {script}")
            res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, timeout=5)
            self.assertEqual(res.returncode, 0, f"bash -n failed for {script}: {res.stderr}")


class TestGuardGitOpsHook(unittest.TestCase):
    def check_cmd(self, command: str, cwd: str = "/workspace") -> dict:
        return run_hook(
            GUARD_GITOPS,
            {
                "toolCall": {"name": "run_command", "args": {"CommandLine": command}},
                "cwd": cwd,
            },
        )

    def test_allows_readonly_commands(self) -> None:
        allowed = [
            "docker ps",
            "docker logs --tail 50 app",
            "docker compose -f docker-compose.yml config",
            "kubectl -n prod get pods",
            "kubectl describe pod foo -n prod",
            "helm template myrel ./chart",
            "helm lint ./chart",
            "argocd app diff myapp",
            "talosctl health -n 10.0.0.1",
            "tofu -chdir=infra plan",
            "terraform -chdir=infra validate",
            "tflint --chdir=infra",
            "ansible-playbook --check --diff site.yml",
            "ansible all -m ping",
            "git push -u origin feat/update-ingress",
            "gh pr list",
            'grep "kubectl apply" README.md',
            "docker compose ps",
        ]
        for cmd in allowed:
            with self.subTest(cmd=cmd):
                res = self.check_cmd(cmd)
                self.assertEqual(res["decision"], "allow", f"Should allow: {cmd} (got {res})")

    def test_denies_mutating_commands(self) -> None:
        denied = [
            "kubectl apply -f x.yaml",
            "kubectl -n prod delete pod foo",
            "helm upgrade app ./chart",
            "argocd app sync myapp",
            "talosctl apply-config -f cp.yaml",
            "terraform apply",
            "tofu -chdir=infra destroy",
            "ansible-playbook site.yml",
            'ansible all -m shell -a "reboot"',
            "docker compose up -d",
            "docker rm -f homelab-agent",
            "docker system prune -af",
            "git push --force origin feat/x",
            "git push origin main",
            "gh pr merge 12",
            "glab mr merge 42",
            "echo ok && kubectl apply -f x.yaml",
            "echo $(kubectl delete pod x)",
            "sudo kubectl delete ns prod",
        ]
        for cmd in denied:
            with self.subTest(cmd=cmd):
                res = self.check_cmd(cmd)
                self.assertEqual(res["decision"], "deny", f"Should deny: {cmd} (got {res})")
                self.assertTrue(res.get("reason"), f"Deny must include reason for: {cmd}")

    def test_git_commit_staged_secrets_and_branch_push(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            }
            subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
            (repo / "README.md").write_text("init\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True, env=env)

            # Pushing from main is denied
            self.assertEqual(self.check_cmd("git push", cwd=str(repo))["decision"], "deny")

            # Pushing from feature branch is allowed
            subprocess.run(["git", "checkout", "-b", "feat/test"], cwd=repo, check=True, capture_output=True)
            self.assertEqual(self.check_cmd("git push", cwd=str(repo))["decision"], "allow")

            # Staging an unencrypted K8s Secret blocks commit
            bad_secret = repo / "app-secret.yaml"
            bad_secret.write_text(
                "apiVersion: v1\nkind: Secret\nmetadata:\n  name: app\nstringData:\n  token: hunter2\n",
                encoding="utf-8",
            )
            subprocess.run(["git", "add", "app-secret.yaml"], cwd=repo, check=True, capture_output=True)
            res = self.check_cmd('git commit -m "add secret"', cwd=str(repo))
            self.assertEqual(res["decision"], "deny", f"Expected deny for unencrypted secret: {res}")

            # Replacing with SOPS-encrypted Secret allows commit
            subprocess.run(["git", "reset", "HEAD", "app-secret.yaml"], cwd=repo, check=True, capture_output=True)
            bad_secret.write_text(
                "apiVersion: v1\nkind: Secret\nmetadata:\n  name: app\ndata:\n"
                "  token: ENC[AES256_GCM,data:abc==,iv:def==,tag:ghi==,type:str]\n"
                "sops:\n  version: 3.9.0\n",
                encoding="utf-8",
            )
            subprocess.run(["git", "add", "app-secret.yaml"], cwd=repo, check=True, capture_output=True)
            res = self.check_cmd('git commit -m "add encrypted secret"', cwd=str(repo))
            self.assertEqual(res["decision"], "allow", f"Expected allow for SOPS secret: {res}")

            # Staging a plaintext private key blocks commit
            key_file = repo / "notes.txt"
            key_file.write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n", encoding="utf-8")
            subprocess.run(["git", "add", "notes.txt"], cwd=repo, check=True, capture_output=True)
            res = self.check_cmd('git commit -m "add key"', cwd=str(repo))
            self.assertEqual(res["decision"], "deny", f"Expected deny for private key: {res}")


class TestGuardSecretsWriteHook(unittest.TestCase):
    def check_write(self, tool_name: str, args: dict) -> dict:
        return run_hook(
            GUARD_SECRETS_WRITE,
            {"toolCall": {"name": tool_name, "args": args}},
        )

    def test_denies_secrets_and_credential_files(self) -> None:
        cases = [
            ("write_file", {"Path": "/workspace/id_test", "Content": "-----BEGIN OPENSSH PRIVATE KEY-----\nxxx"}),
            ("write_file", {"Path": "/workspace/keys.txt", "Content": "AGE-SECRET-KEY-1ABCDEFGH"}),
            (
                "write_file",
                {
                    "Path": "/workspace/secret.yaml",
                    "Content": "apiVersion: v1\nkind: Secret\nmetadata:\n  name: db\nstringData:\n  pw: abc\n",
                },
            ),
            ("write_file", {"Path": "/workspace/.env", "Content": "FOO=bar\n"}),
            (
                "edit_file",
                {
                    "Path": "/workspace/k8s/db.yaml",
                    "Edits": [
                        {
                            "Target": "old",
                            "Replacement": "kind: Secret\nstringData:\n  pw: leaked\n",
                        }
                    ],
                },
            ),
        ]
        for tool_name, args in cases:
            with self.subTest(tool=tool_name, path=args["Path"]):
                res = self.check_write(tool_name, args)
                self.assertEqual(res["decision"], "deny", f"Should deny {tool_name} {args['Path']}: {res}")

    def test_allows_safe_files(self) -> None:
        cases = [
            (
                "write_file",
                {
                    "Path": "/workspace/secret.enc.yaml",
                    "Content": (
                        "apiVersion: v1\nkind: Secret\nmetadata:\n  name: db\ndata:\n"
                        "  pw: ENC[AES256_GCM,data:abc==,iv:def==,tag:ghi==,type:str]\n"
                        "sops:\n  version: 3.9.0\n"
                    ),
                },
            ),
            ("write_file", {"Path": "/workspace/.env.example", "Content": "FOO=\n"}),
            (
                "write_file",
                {
                    "Path": "/workspace/deploy.yaml",
                    "Content": "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: web\n",
                },
            ),
            (
                "edit_file",
                {
                    "Path": "/workspace/deploy.yaml",
                    "Edits": [{"Target": "v1", "Replacement": "v2"}],
                },
            ),
        ]
        for tool_name, args in cases:
            with self.subTest(tool=tool_name, path=args["Path"]):
                res = self.check_write(tool_name, args)
                self.assertEqual(res["decision"], "allow", f"Should allow {tool_name} {args['Path']}: {res}")


class TestPrepareRepoScript(unittest.TestCase):
    PREPARE_SCRIPT = HARNESS_DIR / "skills" / "gitops-mr" / "scripts" / "prepare-repo.sh"

    @staticmethod
    def _parse_kv(stdout: str) -> dict[str, str]:
        data: dict[str, str] = {}
        for line in stdout.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                data[k] = v
        return data

    def test_rejects_protected_branch_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for branch in ("main", "master"):
                proc = subprocess.run(
                    [str(self.PREPARE_SCRIPT), "github:owner/repo", branch, tmp],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                self.assertNotEqual(proc.returncode, 0, f"Expected failure for protected branch {branch}")

    def test_clone_and_isolated_worktrees(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bare = root / "remote" / "demo.git"
            seed = root / "seed"
            workspace = root / "workspace"
            bare.parent.mkdir(parents=True)
            seed.mkdir(parents=True)
            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            }
            subprocess.run(["git", "init", "--bare", "-b", "main", str(bare)], check=True, capture_output=True)
            subprocess.run(["git", "init", "-b", "main", str(seed)], check=True, capture_output=True)
            (seed / "README.md").write_text("hello\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(seed), "add", "README.md"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(seed), "commit", "-m", "init"], check=True, capture_output=True, env=env)
            subprocess.run(["git", "-C", str(seed), "remote", "add", "origin", f"file://{bare}"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(seed), "push", "-u", "origin", "main"], check=True, capture_output=True)

            # First run clones bare repo and creates worktree
            proc1 = subprocess.run(
                [str(self.PREPARE_SCRIPT), f"file://{bare}", "feat/one", str(workspace)],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(proc1.returncode, 0, proc1.stderr)
            info1 = self._parse_kv(proc1.stdout)
            self.assertEqual(info1["DEFAULT_BRANCH"], "main")
            self.assertEqual(info1["BRANCH"], "feat/one")
            self.assertEqual(info1["FORGE"], "unknown")
            self.assertTrue(Path(info1["WORKTREE_DIR"]).is_dir())
            self.assertIn(".worktrees", info1["WORKTREE_DIR"])

            # Second run reuses cloned repo and creates a second isolated worktree
            proc2 = subprocess.run(
                [str(self.PREPARE_SCRIPT), info1["REPO_DIR"], "fix/two", str(workspace)],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(proc2.returncode, 0, proc2.stderr)
            info2 = self._parse_kv(proc2.stdout)
            self.assertEqual(info2["REPO_DIR"], info1["REPO_DIR"])
            self.assertNotEqual(info2["WORKTREE_DIR"], info1["WORKTREE_DIR"])
            self.assertTrue(Path(info1["WORKTREE_DIR"]).is_dir())
            self.assertTrue(Path(info2["WORKTREE_DIR"]).is_dir())

            # Test forge detection without hitting network using url.<base>.insteadOf
            for origin_url, expected_forge, extra_env in (
                ("https://github.com/example/demo.git", "github", {}),
                (
                    "https://gitlab.example.internal/group/demo.git",
                    "gitlab",
                    {"GITLAB_HOST": "gitlab.example.internal"},
                ),
            ):
                subprocess.run(
                    ["git", "-C", info1["REPO_DIR"], "remote", "set-url", "origin", origin_url],
                    check=True,
                    capture_output=True,
                )
                git_env = {
                    **os.environ,
                    **extra_env,
                    "GIT_CONFIG_COUNT": "1",
                    "GIT_CONFIG_KEY_0": f"url.file://{bare}.insteadOf",
                    "GIT_CONFIG_VALUE_0": origin_url,
                }
                proc = subprocess.run(
                    [str(self.PREPARE_SCRIPT), info1["REPO_DIR"], f"chore/{expected_forge}", str(workspace)],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    env=git_env,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                parsed = self._parse_kv(proc.stdout)
                self.assertEqual(parsed["FORGE"], expected_forge, f"Unexpected forge for {origin_url}: {parsed}")


if __name__ == "__main__":
    unittest.main()
