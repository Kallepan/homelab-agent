---
name: gitops-mr
description: >-
  Use this skill when making, committing, pushing, or proposing any change to
  the homelab GitOps repository in /workspace via a GitLab Merge Request.
---

# GitOps Merge Request Workflow

All infrastructure and configuration changes must flow through a GitLab Merge Request on a feature branch. Never push to `main`/`master`, force-push, or merge MRs automatically.

## Steps

1. **Check repository state and create a feature branch**
   ```bash
   git status
   git fetch origin
   git checkout -b <type>/<short-slug> origin/main
   ```
   Use prefixes such as `fix/`, `feat/`, `chore/`, or `docs/`. If the default branch is `master`, branch from `origin/master`.

2. **Make minimal, scoped edits**
   Follow any repository-level or subdirectory `AGENTS.md` conventions in `/workspace`.

3. **Run local validation before committing**
   Match the validation command to the changed files:
   - Compose: `docker compose -f <compose-file> config > /dev/null`
   - Kustomize / Helm: `kubectl kustomize <dir> > /dev/null` or `helm lint <chart> && helm template <rel> <chart> > /dev/null`
   - Terraform / OpenTofu: `tofu fmt -check -recursive`, `tofu validate`, `tflint`, `tofu plan`
   - Ansible: `ansible-playbook --syntax-check <playbook>` and `--check --diff`

4. **Audit staged diff for secrets**
   ```bash
   git add <specific-files>
   git diff --cached --name-only
   git diff --cached
   ```
   Confirm no plaintext credentials, `.env` files, private keys, or unencrypted Kubernetes `Secret` manifests are staged. Encrypted files must contain `sops:` metadata and `ENC[AES256_GCM,` markers.

5. **Commit and push the feature branch**
   ```bash
   git commit -m "<type>(<scope>): <concise summary>"
   git push -u origin <branch-name>
   ```

6. **Open the GitLab Merge Request**
   Prefer the `gitlab` MCP server when available, or fall back to `glab`:
   ```bash
   glab mr create --fill --target-branch main --title "<type>(<scope>): <summary>" --description "$(cat <<'EOF'
   ## Summary
   - What changed and why (include root cause if fixing an incident).

   ## Validation
   - Commands run locally and their result.

   ## Rollback
   - How to revert safely if the change causes issues after merge.
   EOF
   )"
   ```

7. **Check CI pipeline status**
   Inspect the triggered GitLab pipeline via `gitlab` MCP or `glab mr view` / `glab ci status`. Report the MR URL, pipeline status, and any follow-up notes. Do **not** merge the MR.
