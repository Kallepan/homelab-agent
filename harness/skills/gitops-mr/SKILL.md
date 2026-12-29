---
name: gitops-mr
description: >-
  Use this skill when given a repository and change description to implement,
  validate, commit, push, and open a GitLab Merge Request or GitHub Pull
  Request end-to-end and return the PR/MR link.
---

# Autonomous GitOps PR / MR Workflow (GitHub & GitLab)

All infrastructure and repository changes must flow through a feature branch and a **GitLab Merge Request** or **GitHub Pull Request** (matching the repo's remote forge). Never push directly to `main`/`master`, force-push, or merge PRs/MRs automatically.

## Steps

1. **Prepare the repository and an isolated worktree**
   Run [prepare-repo.sh](./scripts/prepare-repo.sh) with the target repo (`github:owner/repo`, `gitlab:group/repo`, full URL, or `/workspace/<name>`) and a descriptive feature branch (`feat/...`, `fix/...`, `chore/...`, `docs/...`):
   ```bash
   ./scripts/prepare-repo.sh <repo-url-or-path> <type>/<short-slug>
   ```
   Use the printed `WORKTREE_DIR` for all edits and commands, and remember `REPO_DIR`, `DEFAULT_BRANCH`, `BRANCH`, and `FORGE` (`github` or `gitlab`).

2. **Discover repository rules and checks**
   Inside `WORKTREE_DIR`, check for and follow any:
   - `AGENTS.md` (root and relevant subdirectories)
   - `README.md`, `justfile`, or `Makefile`
   - CI definitions (`.github/workflows/`, `.gitlab-ci.yml`, `.forgejo/workflows/`)

3. **Implement minimal, scoped changes**
   Keep edits strictly focused on the requested task and aligned with existing repo conventions.

4. **Run local validation and fix failures**
   Run the repo's own check targets first (e.g., `just check`, test suites, linters), plus stack-specific checks as applicable:
   - Compose: `docker compose -f <compose-file> config > /dev/null`
   - Kustomize / Helm: `kubectl kustomize <dir> > /dev/null` or `helm lint <chart> && helm template <rel> <chart> > /dev/null`
   - Terraform / OpenTofu: `tofu fmt -check -recursive`, `tofu validate`, `tflint`, `tofu plan`
   - Ansible: `yamllint .`, `ansible-lint`, `ansible-playbook --syntax-check <playbook>` (and `--check --diff` when applicable)
   Re-run checks after fixing any failures until everything passes.

5. **Audit staged diff for scope and secrets**
   ```bash
   git -C "$WORKTREE_DIR" add <specific-files>
   git -C "$WORKTREE_DIR" diff --cached --name-only
   git -C "$WORKTREE_DIR" diff --cached
   ```
   Confirm no unintended files, plaintext credentials, `.env` files, private keys, or unencrypted Kubernetes `Secret` manifests are staged.

6. **Commit and push the feature branch**
   ```bash
   git -C "$WORKTREE_DIR" commit -m "<type>(<scope>): <concise summary>"
   git -C "$WORKTREE_DIR" push -u origin "$BRANCH"
   ```

7. **Open the PR / MR based on `FORGE` (never auto-merge)**
   - **If `FORGE=gitlab`**: Prefer the `gitlab` MCP server, or fall back to `glab`:
     ```bash
     glab mr create --target-branch "$DEFAULT_BRANCH" --title "<type>(<scope>): <summary>" --description "$(cat <<'EOF'
     ## Summary
     - What changed and why (include root cause if fixing an incident).

     ## Validation
     - Commands run locally and their result.

     ## Rollback
     - How to revert safely if the change causes issues after merge.
     EOF
     )"
     ```
     Then check pipeline status via `gitlab` MCP or `glab ci status`.

   - **If `FORGE=github`**: Prefer the `github` MCP server, or fall back to `gh`:
     ```bash
     gh pr create --base "$DEFAULT_BRANCH" --head "$BRANCH" --title "<type>(<scope>): <summary>" --body "$(cat <<'EOF'
     ## Summary
     - What changed and why (include root cause if fixing an incident).

     ## Validation
     - Commands run locally and their result.

     ## Rollback
     - How to revert safely if the change causes issues after merge.
     EOF
     )"
     ```
     Then check workflow status via `github` MCP (`actions`) or `gh pr checks`.

8. **Clean up the temporary worktree**
   ```bash
   git -C "$REPO_DIR" worktree remove "$WORKTREE_DIR"
   ```

9. **Return a clear final report**
   Always include:
   - Clickable **PR / MR link**
   - Branch mapping (`<branch>` → `<default_branch>`)
   - Concise summary of changes
   - Validation commands run and results
   - Current CI / workflow status
