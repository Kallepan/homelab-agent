#!/usr/bin/env python3
"""Validation tests for the homelab-harness Antigravity plugin."""

from __future__ import annotations

import importlib.util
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
        sh_scripts = sorted(HARNESS_DIR.glob("skills/*/scripts/*.sh"))
        py_scripts = sorted(HARNESS_DIR.glob("skills/*/scripts/*.py"))
        self.assertGreaterEqual(len(sh_scripts), 1, "Expected at least one shell helper script")
        self.assertGreaterEqual(len(py_scripts), 3, "Expected Python helper scripts")
        for script in sh_scripts:
            self.assertTrue(script.stat().st_mode & stat.S_IXUSR, f"Not executable: {script}")
            res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, timeout=5)
            self.assertEqual(res.returncode, 0, f"bash -n failed for {script}: {res.stderr}")
        for script in py_scripts:
            self.assertTrue(script.stat().st_mode & stat.S_IXUSR, f"Not executable: {script}")
            comp = subprocess.run(["python3", "-m", "py_compile", str(script)], capture_output=True, text=True, timeout=10)
            self.assertEqual(comp.returncode, 0, f"py_compile failed for {script}: {comp.stderr}")
            help_res = subprocess.run(["python3", str(script), "--help"], capture_output=True, text=True, timeout=10)
            self.assertEqual(help_res.returncode, 0, f"--help failed for {script}: {help_res.stderr}")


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


class TestDefaultSettings(unittest.TestCase):
    DEFAULTS_PATH = REPO_ROOT / "settings.defaults.json"
    MERGE_SCRIPT = REPO_ROOT / "merge-settings.py"
    PERMISSION_RULE_RE = re.compile(
        r"^(command|read_file|write_file|read_url|execute_url|mcp|unsandboxed)\(.*\)$"
    )

    def test_defaults_json_contents(self) -> None:
        self.assertTrue(self.DEFAULTS_PATH.is_file(), "settings.defaults.json missing")
        data = json.loads(self.DEFAULTS_PATH.read_text(encoding="utf-8"))
        self.assertEqual(data.get("$schema"), "https://antigravity.google/schemas/v1/settings.json")
        self.assertEqual(data.get("agentMode"), "accept-edits")
        self.assertEqual(data.get("sharedServer"), "auto-start")
        self.assertEqual(data.get("usageIndicators"), ["context", "quota", "reset"])
        self.assertNotIn("statusLine", data)
        self.assertIn("/workspace", data.get("trustedWorkspaces", []))

        perms = data.get("permissions", {})
        allow = perms.get("allow", [])
        ask = perms.get("ask", [])
        deny = perms.get("deny", [])

        for bucket, rules in (("allow", allow), ("ask", ask), ("deny", deny)):
            for rule in rules:
                self.assertRegex(
                    rule,
                    self.PERMISSION_RULE_RE,
                    f"Invalid permission rule in {bucket}: {rule}",
                )

        # Verify command(regex:...) rules compile and match expected read-only vs mutating commands
        regex_rules = []
        for rule in allow:
            if rule.startswith("command(regex:") and rule.endswith(")"):
                pattern = rule[len("command(regex:"):-1]
                regex_rules.append(re.compile(pattern))
        self.assertGreaterEqual(len(regex_rules), 8, "Expected regex command allow rules")

        should_match = [
            "kubectl -n prod get pods",
            "docker compose -f docker-compose.yml config --quiet",
            "tofu -chdir=infra plan -no-color",
            "tofu init -backend=false",
            "helm -n prod list",
            "argocd --server argocd.local app diff myapp",
            "talosctl -n 10.0.0.1 health",
            "ansible-playbook -i inv --check site.yml",
            "ansible all -i inv -m ping",
        ]
        for cmd in should_match:
            with self.subTest(should_match=cmd):
                self.assertTrue(
                    any(rx.search(cmd) for rx in regex_rules),
                    f"Expected a regex allow rule to match: {cmd}",
                )

        should_not_match = [
            "kubectl -n prod delete pod foo",
            "docker compose -f docker-compose.yml up -d",
            "tofu -chdir=infra apply",
            "helm upgrade app ./chart",
            "argocd app sync myapp",
            "talosctl apply-config -f cp.yaml",
            "ansible-playbook -i inv site.yml",
            "ansible all -m shell -a reboot",
        ]
        for cmd in should_not_match:
            with self.subTest(should_not_match=cmd):
                self.assertFalse(
                    any(rx.search(cmd) for rx in regex_rules),
                    f"Expected no regex allow rule to match: {cmd}",
                )

        self.assertIn("read_file(/etc/homelab-agent/plugin/)", allow)
        self.assertIn("read_file(/root/.gemini/config/plugins/homelab-harness/)", allow)
        self.assertIn("mcp(homelab-harness_grafana/*)", allow)
        self.assertIn("mcp(homelab-harness_github/*)", allow)
        self.assertIn("mcp(homelab-harness_gitlab/*)", allow)
        for required_script in (
            "command(/etc/homelab-agent/plugin/skills/gitops-mr/scripts/repo-validate.py)",
            "command(/etc/homelab-agent/plugin/skills/k8s-talos-argocd/scripts/cluster-triage.py)",
            "command(/etc/homelab-agent/plugin/skills/docker-compose-triage/scripts/docker-triage.py)",
        ):
            self.assertIn(required_script, allow)
        for required_deny in (
            "write_file(/etc/homelab-agent/)",
            "write_file(/root/.gemini/)",
            "read_file(/root/.ssh/)",
            "read_file(/root/.kube/)",
            "read_file(/root/.config/gh)",
            "read_file(/root/.config/glab-cli)",
            "command(gh pr merge)",
            "command(glab mr merge)",
            "mcp(homelab-harness_github/merge_pull_request)",
            "mcp(homelab-harness_github/delete_repository)",
            "mcp(homelab-harness_github/push_files)",
            "mcp(homelab-harness_github/create_or_update_file)",
            "mcp(homelab-harness_github/delete_file)",
        ):
            self.assertIn(required_deny, deny)

    def test_merge_settings_seeds_merges_and_preserves_malformed(self) -> None:
        self.assertTrue(self.MERGE_SCRIPT.stat().st_mode & stat.S_IXUSR, "merge-settings.py not executable")
        mod = _load_module("merge_settings", self.MERGE_SCRIPT)

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "settings.json"

            # 1) Seed fresh file
            proc = subprocess.run(
                ["python3", str(self.MERGE_SCRIPT), str(self.DEFAULTS_PATH), str(target)],
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            seeded = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(seeded["model"], "Orchestrator (Neon)")
            self.assertNotIn("statusLine", seeded)

            # 2) Preserve user overrides while union-merging lists without duplicates and dropping empty statusLine
            user_cfg = {
                "colorScheme": "light",
                "model": "custom-model",
                "statusLine": {"type": "", "command": "", "enabled": True},
                "permissions": {
                    "allow": ["command(ls)", "mcp(github/list_commits)"],
                },
                "trustedWorkspaces": ["/workspace", "/workspace/extra"],
            }
            target.write_text(json.dumps(user_cfg), encoding="utf-8")
            proc = subprocess.run(
                ["python3", str(self.MERGE_SCRIPT), str(self.DEFAULTS_PATH), str(target)],
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            merged = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(merged["colorScheme"], "light")
            self.assertEqual(merged["model"], "custom-model")
            self.assertNotIn("statusLine", merged)
            self.assertEqual(merged["permissions"]["allow"].count("command(ls)"), 1)
            self.assertIn("mcp(github/list_commits)", merged["permissions"]["allow"])
            self.assertIn("read_file(/etc/homelab-agent/plugin/)", merged["permissions"]["allow"])
            self.assertIn("write_file(/etc/homelab-agent/)", merged["permissions"]["deny"])
            self.assertEqual(merged["trustedWorkspaces"].count("/workspace"), 1)
            self.assertIn("/workspace/extra", merged["trustedWorkspaces"])

            # 3) Preserve valid custom statusLine and union-merge permissions.ask without duplicates
            custom_status = {"type": "command", "command": "~/.gemini/statusline.sh", "enabled": True}
            merged_custom = mod.merge_settings(
                {"permissions": {"ask": ["command(git push)", "command(terraform plan)"]}},
                {
                    "statusLine": custom_status,
                    "permissions": {"ask": ["command(git push)", "mcp(sql/mutate)"]},
                },
            )
            self.assertEqual(merged_custom["statusLine"], custom_status)
            self.assertEqual(merged_custom["permissions"]["ask"].count("command(git push)"), 1)
            self.assertIn("command(terraform plan)", merged_custom["permissions"]["ask"])
            self.assertIn("mcp(sql/mutate)", merged_custom["permissions"]["ask"])

            # 4) Leave malformed JSON untouched (exit 0)
            target.write_text("{not valid json", encoding="utf-8")
            proc = subprocess.run(
                ["python3", str(self.MERGE_SCRIPT), str(self.DEFAULTS_PATH), str(target)],
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(target.read_text(encoding="utf-8"), "{not valid json")


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    import sys
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestSkillHelperScripts(unittest.TestCase):
    REPO_VALIDATE = HARNESS_DIR / "skills" / "gitops-mr" / "scripts" / "repo-validate.py"
    CLUSTER_TRIAGE = HARNESS_DIR / "skills" / "k8s-talos-argocd" / "scripts" / "cluster-triage.py"
    DOCKER_TRIAGE = HARNESS_DIR / "skills" / "docker-compose-triage" / "scripts" / "docker-triage.py"

    def test_repo_validate_list_and_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ok.sh").write_text("#!/usr/bin/env bash\necho ok\n", encoding="utf-8")
            tests_dir = root / "tests"
            tests_dir.mkdir()
            (tests_dir / "test_sample.py").write_text(
                "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n",
                encoding="utf-8",
            )

            lst = subprocess.run(
                ["python3", str(self.REPO_VALIDATE), str(root), "--list"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(lst.returncode, 0, lst.stderr)
            self.assertIn("bash -n", lst.stdout)
            self.assertIn("python unittest", lst.stdout)

            ok_run = subprocess.run(
                ["python3", str(self.REPO_VALIDATE), str(root)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(ok_run.returncode, 0, ok_run.stdout + ok_run.stderr)
            self.assertIn("[PASS] bash -n", ok_run.stdout)
            self.assertIn("[PASS] python unittest", ok_run.stdout)

            (root / "broken.sh").write_text("#!/usr/bin/env bash\nif true; then\n", encoding="utf-8")
            fail_run = subprocess.run(
                ["python3", str(self.REPO_VALIDATE), str(root)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(fail_run.returncode, 1)
            self.assertIn("[FAIL] bash -n", fail_run.stdout)

    def test_repo_validate_detects_tf_helm_kustomize_kubeconform(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Terraform directory
            infra = root / "infra"
            infra.mkdir()
            (infra / "main.tf").write_text('terraform {}\n', encoding="utf-8")

            # Helm chart with templates/
            chart = root / "charts" / "demo"
            (chart / "templates").mkdir(parents=True)
            (chart / "Chart.yaml").write_text("apiVersion: v2\nname: demo\nversion: 0.1.0\n", encoding="utf-8")
            (chart / "templates" / "cm.yaml").write_text("apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: demo\n", encoding="utf-8")

            # Kustomize overlay
            k8s = root / "k8s"
            k8s.mkdir()
            (k8s / "kustomization.yaml").write_text("apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\n", encoding="utf-8")

            # Standalone K8s manifest + SOPS-encrypted manifest (latter must be skipped from standalone kubeconform)
            manifests = root / "manifests"
            manifests.mkdir()
            (manifests / "deploy.yaml").write_text("apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: web\n", encoding="utf-8")
            (manifests / "secret.enc.yaml").write_text(
                "apiVersion: v1\nkind: Secret\nmetadata:\n  name: s\nsops:\n  version: 3.9.0\n",
                encoding="utf-8",
            )

            lst = subprocess.run(
                ["python3", str(self.REPO_VALIDATE), str(root), "--list"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(lst.returncode, 0, lst.stderr)
            out = lst.stdout
            self.assertIn("fmt -check infra", out)
            self.assertIn("tflint infra", out)
            self.assertIn("validate infra", out)
            self.assertIn("helm lint charts/demo", out)
            self.assertIn("helm template charts/demo", out)
            self.assertIn("kubectl kustomize k8s", out)
            self.assertIn("manifests/deploy.yaml", out)
            self.assertNotIn("secret.enc.yaml", out)
            self.assertIn("datreeio/CRDs-catalog", out)

    def test_repo_validate_security_infra_code_and_syntax(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "valid.json").write_text('{"ok": true}\n', encoding="utf-8")
            (root / "config.toml").write_text('[section]\nkey = "value"\n', encoding="utf-8")
            (root / "run.sh").write_text("#!/usr/bin/env bash\necho ok\n", encoding="utf-8")
            (root / "Dockerfile").write_text("FROM alpine:3.20\n", encoding="utf-8")
            wf = root / ".github" / "workflows"
            wf.mkdir(parents=True)
            (wf / "ci.yml").write_text("name: CI\non: push\n", encoding="utf-8")
            (root / "app.py").write_text("print('hi')\n", encoding="utf-8")
            (root / "go.mod").write_text("module example.com/demo\ngo 1.22\n", encoding="utf-8")
            pb = root / "playbooks"
            pb.mkdir()
            (pb / "site.yml").write_text("---\n- hosts: all\n  tasks: []\n", encoding="utf-8")

            lst = subprocess.run(
                ["python3", str(self.REPO_VALIDATE), str(root), "--list"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(lst.returncode, 0, lst.stderr)
            out = lst.stdout
            for expected in (
                "gitleaks dir --redact",
                "json syntax",
                "toml syntax",
                "shellcheck",
                "hadolint Dockerfile",
                "actionlint",
                "ruff check",
                "go vet",
                "go test",
                "ansible-playbook --syntax-check playbooks/site.yml",
            ):
                self.assertIn(expected, out)

            # Verify built-in JSON syntax validation catches malformed JSON
            (root / "bad.json").write_text("{broken", encoding="utf-8")
            mod = _load_module("repo_validate", self.REPO_VALIDATE)
            ok, rc, err = mod.validate_json_files(root, [root / "bad.json"])
            self.assertFalse(ok)
            self.assertEqual(rc, 1)
            self.assertIn("bad.json", err)
            ok_good, _, _ = mod.validate_json_files(root, [root / "valid.json"])
            self.assertTrue(ok_good)

            if mod.tomllib is not None:
                (root / "bad.toml").write_text("key = [unclosed", encoding="utf-8")
                ok_t, _, err_t = mod.validate_toml_files(root, [root / "bad.toml"])
                self.assertFalse(ok_t)
                self.assertIn("bad.toml", err_t)
                ok_t_good, _, _ = mod.validate_toml_files(root, [root / "config.toml"])
                self.assertTrue(ok_t_good)

    def test_cluster_triage_summarizers(self) -> None:
        mod = _load_module("cluster_triage", self.CLUSTER_TRIAGE)
        pods = {
            "items": [
                {
                    "metadata": {"namespace": "app", "name": "healthy"},
                    "status": {"phase": "Running", "containerStatuses": [{"name": "c", "ready": True, "restartCount": 0}]},
                },
                {
                    "metadata": {"namespace": "app", "name": "crashing"},
                    "status": {
                        "phase": "Running",
                        "containerStatuses": [
                            {"name": "web", "ready": False, "restartCount": 5, "state": {"waiting": {"reason": "CrashLoopBackOff"}}}
                        ],
                    },
                },
            ]
        }
        pod_issues = mod.summarize_unhealthy_pods(pods)
        self.assertEqual(len(pod_issues), 1)
        self.assertIn("app/crashing", pod_issues[0])
        self.assertIn("CrashLoopBackOff", pod_issues[0])

        apps = [
            {"metadata": {"name": "ok-app"}, "status": {"sync": {"status": "Synced"}, "health": {"status": "Healthy"}}},
            {"metadata": {"name": "drift-app"}, "status": {"sync": {"status": "OutOfSync"}, "health": {"status": "Degraded"}}},
        ]
        total, app_issues = mod.summarize_argocd_apps(apps)
        self.assertEqual(total, 2)
        self.assertEqual(len(app_issues), 1)
        self.assertIn("drift-app", app_issues[0])

    def test_docker_triage_classifier(self) -> None:
        mod = _load_module("docker_triage", self.DOCKER_TRIAGE)
        raw = "\n".join([
            json.dumps({"Names": "web", "State": "running", "Status": "Up 2 hours (healthy)"}),
            json.dumps({"Names": "worker", "State": "running", "Status": "Up 5 minutes (unhealthy)"}),
            json.dumps({"Names": "db", "State": "exited", "Status": "Exited (1) 2 minutes ago"}),
        ])
        containers = mod.parse_ps_lines(raw)
        healthy, flagged = mod.classify_containers(containers)
        self.assertEqual([c["Names"] for c in healthy], ["web"])
        self.assertEqual([c["Names"] for c in flagged], ["worker", "db"])

    def test_repo_validate_conditional_renovate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
            }
            subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
            renovate_cfg = root / "renovate.json"
            renovate_cfg.write_text('{"extends": ["config:recommended"]}\n', encoding="utf-8")
            subprocess.run(["git", "add", "renovate.json"], cwd=root, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=root, check=True, capture_output=True, env=env)

            # Unchanged on main: should NOT trigger renovate-config-validator
            unchanged = subprocess.run(
                ["python3", str(self.REPO_VALIDATE), str(root), "--list"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(unchanged.returncode, 0, unchanged.stderr)
            self.assertNotIn("renovate-config-validator", unchanged.stdout)

            # Explicit --renovate flag: DOES trigger renovate-config-validator
            forced = subprocess.run(
                ["python3", str(self.REPO_VALIDATE), str(root), "--list", "--renovate"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(forced.returncode, 0, forced.stderr)
            self.assertIn("renovate-config-validator", forced.stdout)
            self.assertIn("--strict --no-global renovate.json", forced.stdout)

            # Modified in working tree on feature branch: DOES trigger automatically
            subprocess.run(["git", "checkout", "-b", "chore/renovate"], cwd=root, check=True, capture_output=True)
            renovate_cfg.write_text('{"extends": ["config:best-practices"]}\n', encoding="utf-8")
            dirty = subprocess.run(
                ["python3", str(self.REPO_VALIDATE), str(root), "--list"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(dirty.returncode, 0, dirty.stderr)
            self.assertIn("renovate-config-validator", dirty.stdout)

            # Committed on feature branch vs main: still DOES trigger automatically
            subprocess.run(["git", "add", "renovate.json"], cwd=root, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "update renovate"], cwd=root, check=True, capture_output=True, env=env)
            committed = subprocess.run(
                ["python3", str(self.REPO_VALIDATE), str(root), "--list"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(committed.returncode, 0, committed.stderr)
            self.assertIn("renovate-config-validator", committed.stdout)


if __name__ == "__main__":
    unittest.main()
