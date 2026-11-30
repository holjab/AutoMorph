# AutoMorph Web & Config v1.0 Cleanup Checklist

This file documents the temporary pre-v1.0 migration script added to upgrade legacy `config.yaml` and `<owner>_options.json` files to the per-repo release channel format, and how to remove it once all installations have upgraded past v1.0.

---

## What Was Done

To avoid scattering legacy string-URL and `<owner>_options.json` fallbacks across `scripts/` and `web/backend/`:

1. **Created [`scripts/migrate_config_yaml.py`](scripts/migrate_config_yaml.py)**:
   - Converts plain-string `repos:` items (`- https://...`, including inside commented-out package blocks) to `{"url": ..., "pre-release": False}`.
   - Hoists legacy package-level `pre-release: True/False` onto each repo entry in that package and removes the package-level `pre-release:` line.
   - Backs up the original file to `config.yaml.bak` and writes atomically.
   - Renames legacy `<owner>_options.json` files to `<owner>_options_<channel>.json` when the channel-suffixed file does not exist yet.
   - Idempotent: does nothing once `config.yaml` and options files are migrated.

2. **Added execution hooks**:
   - [`scripts/main.py`](scripts/main.py): Imports `migrate_config_yaml.migrate_all` and runs it before loading `config.yaml` in `__main__`.
   - [`web/backend/main.py`](web/backend/main.py): Runs `migrate_config_yaml.migrate_all` on startup inside `startup_event()`.

---

## How to Tidy Up for v1.0

### Step 1: Delete the migration script
```bash
git rm scripts/migrate_config_yaml.py
```

### Step 2: Remove the hook from `scripts/main.py`
1. Remove the import block near line 15:
   ```python
   try:
       from migrate_config_yaml import migrate_all as migrate_config_and_options
   except ImportError:
       migrate_config_and_options = None
   ```
2. Remove the call in `if __name__ == "__main__":`:
   ```python
   if migrate_config_and_options:
       migrate_config_and_options(config_file, project_root / "tools" / "automorph-data" / "options")
   ```

### Step 3: Remove the startup hook from `web/backend/main.py`
Inside `startup_event()`, remove the `migrate_config_yaml` block:
```python
    try:
        import migrate_config_yaml
        config_yaml_file = PROJECT_ROOT / "tools" / "automorph-data" / "config.yaml"
        options_dir = PROJECT_ROOT / "tools" / "automorph-data" / "options"
        if config_yaml_file.is_file():
            migrate_config_yaml.migrate_all(config_yaml_file, options_dir)
    except Exception as e:
        logger.warning(f"Could not check/migrate config.yaml on startup: {e}")
```

### Step 4: Remove this checklist
```bash
git rm MIGRATION_WEB_V1.md
```
