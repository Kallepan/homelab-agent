---
name: sops-secrets
description: >-
  Use this skill when inspecting, creating, updating, or verifying SOPS + age
  encrypted secret files in /workspace without exposing plaintext credentials.
---

# SOPS + age Secrets Handling

Never write plaintext secrets to disk inside `/workspace`, never echo decrypted values into chat output, and never commit unencrypted credentials.

## Steps

1. **Check `.sops.yaml` configuration**
   ```bash
   ls -la .sops.yaml
   ```
   By default, the `homelab-agent` container does **not** hold SOPS private keys (least privilege). Encrypting new files uses the public recipient keys defined in `.sops.yaml`; decrypting or editing existing encrypted files must be done by a human on their workstation unless a decryption key is explicitly provided.

2. **Inspect encrypted structure without leaking secret values**
   Check key names only (e.g., via `yq` on decrypted YAML keys, never printing values):
   ```bash
   sops -d <file.enc.yaml> | yq 'keys'
   ```
   For Kubernetes `Secret` manifests, inspect only `data` / `stringData` key names:
   ```bash
   sops -d <secret.enc.yaml> | yq '(.data // {}) | keys'
   ```

3. **Create or encrypt a file**
   Ensure the filename matches a `creation_rules` pattern in `.sops.yaml`, then encrypt in place:
   ```bash
   sops -e -i <path/to/secret.yaml>
   ```
   Prefer updating individual keys with `sops --set` rather than decrypting full files to disk.

4. **Verify encryption markers before committing**
   ```bash
   git diff --cached -- <path/to/secret.yaml>
   ```
   Confirm that:
   - Encrypted values contain `ENC[AES256_GCM,`
   - A top-level `sops:` metadata block is present
   - No plaintext `.env`, `keys.txt`, `*.key`, `*.pem`, `kubeconfig`, or `talosconfig` files are staged.
