---
name: iac-terraform-ansible
description: >-
  Use this skill when planning, linting, validating, or dry-running
  Terraform/OpenTofu stacks or Ansible playbooks in /workspace before opening
  a GitLab Merge Request.
---

# Terraform / OpenTofu & Ansible (Read-Only Planning)

Never run `terraform apply`, `tofu apply`, `destroy`, `import`, state mutations, or non-check Ansible runs. All changes are validated read-only and submitted via a GitLab MR.

## Terraform / OpenTofu Workflow

Check whether the directory uses `tofu` or `terraform` and stick to the repository's convention:

1. **Formatting and static validation**
   ```bash
   tofu -chdir=<dir> fmt -check -recursive
   tofu -chdir=<dir> init -backend=true   # or -backend=false for syntax-only checks
   tofu -chdir=<dir> validate
   tflint --chdir=<dir>
   ```

2. **Drift inspection and plan (read-only)**
   ```bash
   tofu -chdir=<dir> plan -no-color
   ```
   Review the full diff (`+` create, `~` update in-place, `-` destroy, `-/+` replace). Flag any unexpected replacements or deletions prominently in the MR description.

3. **State inspection (read-only)**
   ```bash
   tofu -chdir=<dir> state list
   tofu -chdir=<dir> state show <address>
   ```
   Never run `state rm/mv/push`, `taint/untaint`, or `force-unlock`.

## Ansible Workflow

1. **Syntax check**
   ```bash
   ansible-playbook --syntax-check -i <inventory> <playbook>
   ```

2. **Dry-run with diff**
   ```bash
   ansible-playbook --check --diff -i <inventory> <playbook>
   ```
   Always include `--check` (or `-C`). For ad-hoc verification, only read-only modules (`ping`, `setup`, `gather_facts`) are permitted:
   ```bash
   ansible <group> -i <inventory> -m ping
   ```

3. **Submit via GitLab MR**
   Include the sanitized plan/check summary (redacting any sensitive outputs) in the MR description using the `gitops-mr` skill.
