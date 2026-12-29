#!/usr/bin/env python3
"""Auto-detect and run read-only validation checks in a repository."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

try:
    import tomllib  # Python 3.11+
except ImportError:
    tomllib = None  # type: ignore[assignment]

IGNORED_DIRS = {
    ".git", ".terraform", ".venv", "venv", "node_modules", ".devbox",
    ".worktrees", "__pycache__", ".ansible",
}
COMPOSE_NAMES = {"docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"}
RENOVATE_CONFIG_PATHS = (
    "renovate.json",
    "renovate.json5",
    ".renovaterc",
    ".renovaterc.json",
    ".renovaterc.json5",
    ".github/renovate.json",
    ".github/renovate.json5",
    ".gitlab/renovate.json",
    ".gitlab/renovate.json5",
)
JUST_CHECK_RE = re.compile(r"(?m)^check(?:\s+[^:]*)?:")
K8S_APIVERSION_RE = re.compile(r"(?m)^apiVersion\s*:")
K8S_KIND_RE = re.compile(r"(?m)^kind\s*:")
SOPS_META_RE = re.compile(r"(?m)^sops\s*:")
CRD_SCHEMA_URL = (
    "https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/"
    "{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json"
)


@dataclass
class Check:
    label: str
    cmd: list[str]
    skip_reason: str | None = None
    pipe_cmd: list[str] | None = None
    pre_cmd: list[str] | None = None
    fn: Callable[[], tuple[bool, int, str]] | None = None


def walk_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS)
        base = Path(dirpath)
        for name in sorted(filenames):
            found.append(base / name)
    return found


def has_just_check(root: Path) -> bool:
    for name in ("justfile", "Justfile"):
        jf = root / name
        if jf.is_file():
            try:
                if JUST_CHECK_RE.search(jf.read_text(encoding="utf-8")):
                    return True
            except OSError:
                pass
    return False


def has_pytest_config(root: Path) -> bool:
    if (root / "pytest.ini").is_file() or (root / "conftest.py").is_file():
        return True
    if (root / "tests" / "conftest.py").is_file():
        return True
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        try:
            if "[tool.pytest" in pyproject.read_text(encoding="utf-8", errors="ignore"):
                return True
        except OSError:
            pass
    return False


def docker_compose_available() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        res = subprocess.run(
            ["docker", "compose", "version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def validate_json_files(root: Path, files: list[Path]) -> tuple[bool, int, str]:
    errors: list[str] = []
    for path in files:
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append(f"{path.relative_to(root)}: {exc}")
    if errors:
        return False, 1, "\n".join(errors)
    return True, 0, ""


def validate_toml_files(root: Path, files: list[Path]) -> tuple[bool, int, str]:
    assert tomllib is not None
    errors: list[str] = []
    for path in files:
        try:
            tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append(f"{path.relative_to(root)}: {exc}")
    if errors:
        return False, 1, "\n".join(errors)
    return True, 0, ""


def is_standalone_k8s_manifest(path: Path, rel_parts: tuple[str, ...]) -> bool:
    name_lc = path.name.lower()
    if path.suffix not in (".yml", ".yaml"):
        return False
    if name_lc in ("chart.yaml", "kustomization.yaml", "kustomization.yml") or name_lc.startswith("values"):
        return False
    if "templates" in rel_parts:
        return False
    if name_lc in COMPOSE_NAMES or name_lc.startswith("docker-compose."):
        return False
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    if SOPS_META_RE.search(text):
        return False
    return bool(K8S_APIVERSION_RE.search(text) and K8S_KIND_RE.search(text))


def build_kubeconform_cmd(use_crd_schemas: bool) -> list[str]:
    cmd = ["kubeconform", "-strict", "-ignore-missing-schemas", "-summary"]
    if use_crd_schemas:
        cmd.extend(["-schema-location", "default", "-schema-location", CRD_SCHEMA_URL])
    return cmd


def git_changed_files(root: Path) -> set[str]:
    """Return relative paths added/modified in working tree or on current branch vs default base."""
    changed: set[str] = set()
    try:
        status = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if status.returncode == 0:
            for line in status.stdout.splitlines():
                if len(line) < 4:
                    continue
                entry = line[3:].strip()
                if " -> " in entry:
                    entry = entry.split(" -> ", 1)[1].strip()
                entry = entry.strip('"')
                if (root / entry).is_file():
                    changed.add(entry)
    except (OSError, subprocess.SubprocessError):
        return changed

    base_ref = ""
    for candidate in ("refs/remotes/origin/HEAD", "origin/main", "origin/master", "main", "master"):
        try:
            ref_res = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "--verify", "--quiet", candidate],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if ref_res.returncode == 0:
                base_ref = candidate
                break
        except (OSError, subprocess.SubprocessError):
            break

    if base_ref:
        try:
            diff = subprocess.run(
                ["git", "-C", str(root), "diff", "--name-only", "--diff-filter=ACMR", f"{base_ref}...HEAD"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if diff.returncode == 0:
                for line in diff.stdout.splitlines():
                    entry = line.strip()
                    if entry and (root / entry).is_file():
                        changed.add(entry)
        except (OSError, subprocess.SubprocessError):
            pass

    return changed


def discover_checks(
    root: Path,
    tf_init: bool = False,
    use_crd_schemas: bool = True,
    force_renovate: bool = False,
) -> list[Check]:
    """Return auto-detected read-only checks for root."""
    files = walk_files(root)
    rel = lambda p: str(p.relative_to(root))  # noqa: E731
    checks: list[Check] = []
    has_kubeconform = bool(shutil.which("kubeconform"))
    kc_cmd = build_kubeconform_cmd(use_crd_schemas=use_crd_schemas)

    # Secrets scan (always redacted so matched secrets never enter output/context)
    checks.append(
        Check(
            "gitleaks dir --redact",
            ["gitleaks", "dir", "--redact", "."],
            skip_reason=None if shutil.which("gitleaks") else "gitleaks not installed",
        )
    )

    # Repo-defined check target
    ran_just_check = False
    if has_just_check(root):
        if shutil.which("just"):
            checks.append(Check("just check", ["just", "check"]))
            ran_just_check = True
        else:
            checks.append(Check("just check", ["just", "check"], skip_reason="just not installed"))

    # Built-in JSON & TOML syntax checks (stdlib only)
    json_files = [p for p in files if p.suffix == ".json"]
    if json_files:
        checks.append(
            Check(
                f"json syntax ({len(json_files)} file(s))",
                ["python3", "<json.loads>"],
                fn=lambda r=root, fs=json_files: validate_json_files(r, fs),
            )
        )

    toml_files = [p for p in files if p.suffix == ".toml"]
    if toml_files:
        checks.append(
            Check(
                f"toml syntax ({len(toml_files)} file(s))",
                ["python3", "<tomllib.loads>"],
                skip_reason=None if tomllib is not None else "python < 3.11 (tomllib unavailable)",
                fn=lambda r=root, fs=toml_files: validate_toml_files(r, fs) if tomllib is not None else (True, 0, ""),
            )
        )

    # Shell scripts: bash -n + shellcheck
    sh_files = [rel(p) for p in files if p.suffix == ".sh"]
    if sh_files:
        checks.append(Check("bash -n", ["bash", "-n", *sh_files]))
        checks.append(
            Check(
                "shellcheck",
                ["shellcheck", "-S", "warning", *sh_files],
                skip_reason=None if shutil.which("shellcheck") else "shellcheck not installed",
            )
        )

    # Dockerfiles: hadolint
    dockerfiles = [rel(p) for p in files if p.name == "Dockerfile" or p.name.startswith("Dockerfile.")]
    if dockerfiles:
        has_hadolint = bool(shutil.which("hadolint"))
        for df in dockerfiles:
            checks.append(
                Check(
                    f"hadolint {df}",
                    ["hadolint", df],
                    skip_reason=None if has_hadolint else "hadolint not installed",
                )
            )

    # GitHub Actions workflows: actionlint
    has_gh_workflows = any(
        len(parts) >= 3 and parts[0] == ".github" and parts[1] == "workflows" and p.suffix in (".yml", ".yaml")
        for p in files
        for parts in (p.relative_to(root).parts,)
    )
    if has_gh_workflows:
        checks.append(
            Check(
                "actionlint",
                ["actionlint"],
                skip_reason=None if shutil.which("actionlint") else "actionlint not installed",
            )
        )

    # Python: ruff + pytest / unittest
    py_files = [p for p in files if p.suffix == ".py"]
    if py_files:
        checks.append(
            Check(
                "ruff check",
                ["ruff", "check", "."],
                skip_reason=None if shutil.which("ruff") else "ruff not installed",
            )
        )

    has_tests = (root / "tests").is_dir() and any(
        p.name.startswith("test_") and p.suffix == ".py"
        for p in files
        if "tests" in p.relative_to(root).parts
    )
    if has_pytest_config(root):
        checks.append(
            Check(
                "pytest",
                ["pytest"],
                skip_reason=None if shutil.which("pytest") else "pytest not installed",
            )
        )
    elif has_tests:
        checks.append(Check("python unittest", [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"]))

    # Go: go vet + go test
    if (root / "go.mod").is_file():
        has_go = bool(shutil.which("go"))
        checks.append(
            Check("go vet", ["go", "vet", "./..."], skip_reason=None if has_go else "go not installed")
        )
        checks.append(
            Check("go test", ["go", "test", "./..."], skip_reason=None if has_go else "go not installed")
        )

    # YAML & Ansible
    if not ran_just_check and (root / ".yamllint").is_file():
        checks.append(
            Check(
                "yamllint",
                ["yamllint", "."],
                skip_reason=None if shutil.which("yamllint") else "yamllint not installed",
            )
        )

    if not ran_just_check and ((root / "ansible.cfg").is_file() or (root / "playbooks").is_dir()):
        checks.append(
            Check(
                "ansible-lint",
                ["ansible-lint"],
                skip_reason=None if shutil.which("ansible-lint") else "ansible-lint not installed",
            )
        )

    playbooks = [
        rel(p)
        for p in files
        if p.relative_to(root).parts[0] == "playbooks"
        and len(p.relative_to(root).parts) == 2
        and p.suffix in (".yml", ".yaml")
    ]
    if not ran_just_check and playbooks:
        has_ap = bool(shutil.which("ansible-playbook"))
        inv_args = ["-i", "inventory/hosts.yml"] if (root / "inventory" / "hosts.yml").is_file() else []
        for pb in playbooks:
            checks.append(
                Check(
                    f"ansible-playbook --syntax-check {pb}",
                    ["ansible-playbook", *inv_args, pb, "--syntax-check"],
                    skip_reason=None if has_ap else "ansible-playbook not installed",
                )
            )

    # Helm charts: lint + template (piped to kubeconform when installed)
    chart_dirs = sorted({p.parent for p in files if p.name == "Chart.yaml"})
    has_helm = bool(shutil.which("helm"))
    for cdir in chart_dirs:
        rdir = rel(cdir)
        checks.append(
            Check(
                f"helm lint {rdir}",
                ["helm", "lint", rdir],
                skip_reason=None if has_helm else "helm not installed",
            )
        )
        if (cdir / "templates").is_dir():
            release_name = cdir.name or "release"
            label = f"helm template {rdir} | kubeconform" if has_kubeconform else f"helm template {rdir}"
            checks.append(
                Check(
                    label,
                    ["helm", "template", release_name, rdir],
                    skip_reason=None if has_helm else "helm not installed",
                    pipe_cmd=kc_cmd if has_kubeconform else None,
                )
            )

    # Kustomize overlays: build (piped to kubeconform when installed)
    kustomize_dirs = sorted({p.parent for p in files if p.name in ("kustomization.yaml", "kustomization.yml")})
    has_kubectl = bool(shutil.which("kubectl"))
    for kdir in kustomize_dirs:
        rdir = rel(kdir)
        label = f"kubectl kustomize {rdir} | kubeconform" if has_kubeconform else f"kubectl kustomize {rdir}"
        checks.append(
            Check(
                label,
                ["kubectl", "kustomize", rdir],
                skip_reason=None if has_kubectl else "kubectl not installed",
                pipe_cmd=kc_cmd if has_kubeconform else None,
            )
        )

    # Standalone Kubernetes YAML manifests (excluding SOPS-encrypted files)
    standalone_k8s = [
        rel(p)
        for p in files
        if is_standalone_k8s_manifest(p, p.relative_to(root).parts)
    ]
    if standalone_k8s:
        checks.append(
            Check(
                f"kubeconform ({len(standalone_k8s)} manifest(s))",
                [*kc_cmd, *standalone_k8s],
                skip_reason=None if has_kubeconform else "kubeconform not installed",
            )
        )

    # Terraform / OpenTofu stacks: fmt -check, tflint, validate
    tf_dirs = sorted({p.parent for p in files if p.suffix == ".tf"})
    tf_bin = shutil.which("tofu") or shutil.which("terraform")
    tf_name = os.path.basename(tf_bin) if tf_bin else "tofu"
    has_tflint = bool(shutil.which("tflint"))
    for tdir in tf_dirs:
        rdir = rel(tdir)
        checks.append(
            Check(
                f"{tf_name} fmt -check {rdir}",
                [tf_name, f"-chdir={rdir}", "fmt", "-check"],
                skip_reason=None if tf_bin else "tofu/terraform not installed",
            )
        )
        checks.append(
            Check(
                f"tflint {rdir}",
                ["tflint", f"--chdir={rdir}"],
                skip_reason=None if has_tflint else "tflint not installed",
            )
        )
        initialized = (tdir / ".terraform").is_dir()
        if not tf_bin:
            val_skip = "tofu/terraform not installed"
            pre_cmd = None
        elif initialized:
            val_skip = None
            pre_cmd = None
        elif tf_init:
            val_skip = None
            pre_cmd = [tf_name, f"-chdir={rdir}", "init", "-backend=false", "-input=false"]
        else:
            val_skip = "not initialized (re-run with --tf-init to run validate)"
            pre_cmd = None
        checks.append(
            Check(
                f"{tf_name} validate {rdir}",
                [tf_name, f"-chdir={rdir}", "validate"],
                skip_reason=val_skip,
                pre_cmd=pre_cmd,
            )
        )

    # Conditional Renovate config validation (runs only when Renovate files changed or --renovate passed)
    existing_renovate = [p for p in RENOVATE_CONFIG_PATHS if (root / p).is_file()]
    if existing_renovate:
        if force_renovate:
            selected_renovate = existing_renovate
        else:
            changed = git_changed_files(root)
            selected_renovate = [p for p in existing_renovate if p in changed]
        if selected_renovate:
            if shutil.which("renovate-config-validator"):
                ren_cmd = ["renovate-config-validator", "--strict", "--no-global", *selected_renovate]
                ren_skip = None
            elif shutil.which("npx"):
                ren_cmd = [
                    "npx", "--yes", "--package", "renovate", "--",
                    "renovate-config-validator", "--strict", "--no-global", *selected_renovate,
                ]
                ren_skip = None
            else:
                ren_cmd = ["renovate-config-validator", "--strict", "--no-global", *selected_renovate]
                ren_skip = "neither renovate-config-validator nor npx installed"
            checks.append(
                Check(
                    f"renovate-config-validator ({len(selected_renovate)} file(s))",
                    ren_cmd,
                    skip_reason=ren_skip,
                )
            )

    # Docker Compose files
    compose_files = [
        p for p in files
        if p.name in COMPOSE_NAMES or (p.name.startswith("docker-compose.") and p.suffix in (".yml", ".yaml"))
    ]
    compose_files = [p for p in compose_files if "templates" not in p.relative_to(root).parts]
    if compose_files:
        compose_ok = docker_compose_available()
        for cf in compose_files:
            rcf = rel(cf)
            checks.append(
                Check(
                    f"docker compose config {rcf}",
                    ["docker", "compose", "-f", rcf, "config", "--quiet"],
                    skip_reason=None if compose_ok else "docker compose unavailable",
                )
            )

    return checks


def truncate_output(text: str, max_lines: int = 40) -> str:
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return "\n".join(lines)
    return "\n".join([*lines[:max_lines], f"... ({len(lines) - max_lines} more lines truncated)"])


def run_check(check: Check, root: Path) -> tuple[bool, int, str]:
    if check.fn is not None:
        return check.fn()

    if check.pre_cmd:
        pre = subprocess.run(check.pre_cmd, cwd=str(root), capture_output=True, text=True, timeout=180)
        if pre.returncode != 0:
            combined = "\n".join(p.strip() for p in (pre.stdout, pre.stderr) if p.strip())
            return False, pre.returncode, f"pre-step failed: {' '.join(check.pre_cmd)}\n{combined}"

    res = subprocess.run(check.cmd, cwd=str(root), capture_output=True, text=True, timeout=180)
    if res.returncode != 0:
        combined = "\n".join(p.strip() for p in (res.stdout, res.stderr) if p.strip())
        return False, res.returncode, combined

    if check.pipe_cmd:
        piped = subprocess.run(
            check.pipe_cmd,
            cwd=str(root),
            input=res.stdout,
            capture_output=True,
            text=True,
            timeout=180,
        )
        combined = "\n".join(p.strip() for p in (piped.stdout, piped.stderr) if p.strip())
        return piped.returncode == 0, piped.returncode, combined

    return True, 0, ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Auto-detect and run read-only validation checks in a repository.")
    parser.add_argument("repo_dir", nargs="?", default=".", help="Repository path to validate (default: .)")
    parser.add_argument("--list", action="store_true", help="List detected checks without running them.")
    parser.add_argument(
        "--tf-init",
        action="store_true",
        help="Run 'tofu/terraform init -backend=false' before validate when .terraform/ is missing.",
    )
    parser.add_argument(
        "--no-crd-schemas",
        action="store_true",
        help="Disable Datree CRDs-catalog remote schema lookup in kubeconform.",
    )
    parser.add_argument(
        "--renovate",
        action="store_true",
        help="Validate Renovate config files even if unchanged in git.",
    )
    args = parser.parse_args(argv)

    root = Path(args.repo_dir).resolve()
    if not root.is_dir():
        print(f"ERROR: Directory not found: {root}", file=sys.stderr)
        return 1

    checks = discover_checks(
        root,
        tf_init=args.tf_init,
        use_crd_schemas=not args.no_crd_schemas,
        force_renovate=args.renovate,
    )
    if not checks:
        print(f"No automated checks detected in {root}.")
        return 0

    if args.list:
        for ch in checks:
            cmd_str = " ".join(ch.cmd)
            if ch.pipe_cmd:
                cmd_str = f"{cmd_str} | {' '.join(ch.pipe_cmd)}"
            suffix = f" [SKIP: {ch.skip_reason}]" if ch.skip_reason else ""
            print(f"- {ch.label}: {cmd_str}{suffix}")
        return 0

    passed = 0
    failed = 0
    skipped = 0

    print(f"Validating {root} ({len(checks)} check(s)):")
    for ch in checks:
        if ch.skip_reason:
            skipped += 1
            print(f"  [SKIP] {ch.label} ({ch.skip_reason})")
            continue
        try:
            ok, rc, output = run_check(ch, root)
        except (OSError, subprocess.SubprocessError) as exc:
            failed += 1
            print(f"  [FAIL] {ch.label}: {exc}")
            continue
        if ok:
            passed += 1
            print(f"  [PASS] {ch.label}")
        else:
            failed += 1
            print(f"  [FAIL] {ch.label} (exit {rc})")
            if output:
                print(truncate_output(output))

    print(f"\nSummary: {passed} passed, {failed} failed, {skipped} skipped.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
