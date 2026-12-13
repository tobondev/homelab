#!/usr/bin/env python3

import argparse
import os
import shutil
import subprocess
from pathlib import Path


def get_tracked_directories():
    """Returns a set of all directories currently tracked or staged in Git."""
    try:
        result = subprocess.run(
            ["git", "ls-files"], capture_output=True, text=True, check=True
        )
        # Extract the parent directory of every file Git knows about
        return {Path(f).parent for f in result.stdout.splitlines()}
    except subprocess.CalledProcessError as e:
        print(f"Error querying git for tracked files: {e.stderr}")
        return set()


def get_decrypted_sops(sops_file_path):
    """Decrypts a SOPS file and returns its plaintext string."""
    try:
        result = subprocess.run(
            ["sops", "-d", "--input-type", "dotenv", str(sops_file_path)],
            capture_output=True, text=True, check=True
        )
        return result.stdout
    except subprocess.CalledProcessError as e:
        print(f"Error decrypting {sops_file_path}: {e.stderr}")
        return None


def parse_dotenv(text):
    """Parses dotenv text into an ordered list of entries.

    Each entry is ("comment", text) or ("var", key, value). Blank lines, a
    trailing newline and whitespace around keys and values are ignored, because
    SOPS drops or normalizes them on decrypt. Comments and ordering are kept:
    SOPS stores comments encrypted, and a changed comment should be re-encrypted.
    """
    entries = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            entries.append(("comment", line[1:].strip()))
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        entries.append(("var", key.strip(), value.strip()))
    return entries


def describe_difference(env_entries, sops_entries):
    """Summarizes how two parsed files differ. Prints key names only, never values or comments."""
    env_vars = {e[1]: e[2] for e in env_entries if e[0] == "var"}
    sops_vars = {e[1]: e[2] for e in sops_entries if e[0] == "var"}
    only_env = sorted(env_vars.keys() - sops_vars.keys())
    only_sops = sorted(sops_vars.keys() - env_vars.keys())
    changed = sorted(k for k in env_vars.keys() & sops_vars.keys() if env_vars[k] != sops_vars[k])
    parts = []
    if only_env:
        parts.append("only in .env: " + ", ".join(only_env))
    if only_sops:
        parts.append("only in .sops.env: " + ", ".join(only_sops))
    if changed:
        parts.append("value differs: " + ", ".join(changed))
    if not parts:
        parts.append("comments or ordering differ (comment text not shown)")
    return "; ".join(parts)


def encrypt_to_sops(env_path, sops_path):
    """Encrypts a .env file and writes it to a .sops.env file.

    The encrypted output is captured first and written atomically, so a failed
    encryption can never truncate an existing .sops.env.
    """
    try:
        result = subprocess.run(
            ["sops", "-e", "--input-type", "dotenv", str(env_path)],
            capture_output=True, text=True, check=True
        )
    except subprocess.CalledProcessError as e:
        print(f"Error encrypting {env_path}: {e.stderr}")
        return False

    tmp_path = sops_path.with_name(sops_path.name + ".tmp")
    try:
        tmp_path.write_text(result.stdout)
        if sops_path.exists():
            shutil.copymode(sops_path, tmp_path)
        os.replace(tmp_path, sops_path)
        return True
    except OSError as e:
        print(f"Error writing {sops_path}: {e}")
        tmp_path.unlink(missing_ok=True)
        return False


def ensure_hook_script(target_dir, source_hook_path):
    """Copies the hook script to the target directory and ensures it is executable."""
    if not source_hook_path.is_file():
        print(f"[WARNING] Master hook script {source_hook_path} not found. Skipping hook sync.")
        return False

    target_hook_path = target_dir / source_hook_path.name

    try:
        # To avoid unnecessary writes that update file timestamps, check if contents match
        if target_hook_path.exists() and target_hook_path.read_text() == source_hook_path.read_text():
            # Ensure it has executable permissions even if contents match
            target_hook_path.chmod(target_hook_path.stat().st_mode | 0o111)
            return False

        # Copy the file (preserves metadata)
        shutil.copy2(source_hook_path, target_hook_path)
        # Make it executable (chmod +x)
        target_hook_path.chmod(target_hook_path.stat().st_mode | 0o111)
        return True
    except Exception as e:
        print(f"Error copying hook script to {target_dir}: {e}")
        return False


def main():
    parser = argparse.ArgumentParser(description="Keep .sops.env files in sync with .env files.")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="explain why a file is outdated (key names only, never values)")
    args, _ = parser.parse_known_args()

    # Resolve the directory where this python script lives to find sops-decrypt.sh
    script_dir = Path(__file__).resolve().parent
    source_hook = script_dir / "sops-decrypt.sh"

    tracked_dirs = get_tracked_directories()

    if not tracked_dirs:
        print("No tracked files found. Is this a Git repository?")
        return

    updated = 0
    created = 0
    unchanged = 0
    hooks_synced = 0

    # Only iterate through directories that exist in the current branch
    for d in tracked_dirs:
        env_path = d / '.env'

        # If the directory doesn't have an .env, skip it
        if not env_path.is_file():
            continue

        sops_path = d / '.sops.env'

        with open(env_path, 'r') as f:
            env_content = f.read()

        if not sops_path.exists():
            print(f"[MISSING] {sops_path} not found. Encrypting...")
            if encrypt_to_sops(env_path, sops_path):
                created += 1
        else:
            sops_content = get_decrypted_sops(sops_path)
            if sops_content is None:
                continue

            env_entries = parse_dotenv(env_content)
            sops_entries = parse_dotenv(sops_content)

            # Compare variables and comments, not the raw text. SOPS drops blank lines
            # and normalizes whitespace on decrypt, so a textual comparison re-encrypts
            # unchanged files on every run.
            if env_entries != sops_entries:
                print(f"[OUTDATED] {sops_path} differs from {env_path}. Updating...")
                if args.verbose:
                    print(f"           {describe_difference(env_entries, sops_entries)}")
                if encrypt_to_sops(env_path, sops_path):
                    updated += 1
            else:
                unchanged += 1
                if args.verbose and env_content != sops_content:
                    print(f"[UNCHANGED] {sops_path}: only blank lines or whitespace differ")

        # If the directory has a .sops.env file (newly created or existing), ensure the hook is present
        if sops_path.exists():
            if ensure_hook_script(d, source_hook):
                print(f"[HOOK SYNCED] Placed/Updated {source_hook.name} in {d}")
                hooks_synced += 1

    print("\n--- SOPS Sync Complete ---")
    print(f"Created: {created} | Updated: {updated} | Unchanged: {unchanged}")
    print(f"Hooks Placed/Updated: {hooks_synced}")


if __name__ == "__main__":
    main()
