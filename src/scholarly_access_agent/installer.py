"""Install only skill instructions; never package sessions or downloaded PDFs."""
import hashlib
import json
from pathlib import Path
import shutil
import zipfile
import sys

import sysconfig

SKILLS = ("snu-library-scholarly-access", "research-lineage", "research-topic-scout", "research-pilot")
ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = ROOT / "skills"
if not (SKILLS_DIR / SKILLS[0]).is_dir():
    SKILLS_DIR = Path(sysconfig.get_path("data")) / "share/snu-research-agent"
    ROOT = Path.cwd()
SOURCE = SKILLS_DIR / SKILLS[0]  # kept for callers that expect the main skill path
RUNTIME_HINT = "references/local-runtime.md"


def fingerprint(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode("utf-8")).hexdigest()


def skill_files(folder):
    files = {}
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder).as_posix()
        if path.is_file() and rel != RUNTIME_HINT:
            content = path.read_bytes()
            if path.suffix.lower() in (".md", ".json", ".yml", ".yaml"):
                content = content.replace(b"\r\n", b"\n")
            files[rel] = hashlib.sha256(content).hexdigest()
    return files


def inspect_installation(source, destination):
    expected, actual = skill_files(source), skill_files(destination)
    missing = sorted(expected.keys() - actual.keys())
    changed = sorted(k for k in expected.keys() & actual.keys() if expected[k] != actual[k])
    extra = sorted(actual.keys() - expected.keys())
    status = ("source_missing" if "SKILL.md" not in expected else
              "missing" if "SKILL.md" not in actual else
              "drift" if missing or changed else "current")
    # Unmanaged client files are listed separately from the shipped-content version.
    installed_core = {k: actual[k] for k in expected.keys() & actual.keys()}
    return {"status": status, "source_path": str(source), "installed_path": str(destination),
            "source_version": fingerprint(expected), "installed_version": fingerprint(installed_core),
            "missing": missing, "changed": changed, "extra": extra}


def check_installations(home):
    entries = {client: {name: inspect_installation(SKILLS_DIR / name, home / client / "skills" / name)
                        for name in SKILLS} for client in (".codex", ".claude")}
    ok = all(row["status"] == "current" for skills in entries.values() for row in skills.values())
    print(json.dumps({"ok": ok, "clients": entries}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def install(destination: Path, executable: Path, source: Path = SOURCE):
    shutil.copytree(source, destination, dirs_exist_ok=True)
    (destination / "references").mkdir(exist_ok=True)
    (destination / "references/local-runtime.md").write_text(
        "# Local CLI fallback\n\nExecutable: `" + str(executable) + "`\n", encoding="utf-8")


def main():
    executable = Path(sys.executable).parent / "scholarly-access-agent"
    for name in SKILLS:
        source = SKILLS_DIR / name
        if not source.is_dir():
            continue
        for client in (".codex", ".claude"):
            install(Path.home() / client / "skills" / name, executable, source)
        output = ROOT / "dist" / (name + ".zip")
        output.parent.mkdir(exist_ok=True)
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(source.rglob("*")):
                if path.is_file() and path.name != "local-runtime.md":
                    archive.write(path, path.relative_to(source.parent))
        print(f"Installed {name} for Codex and Claude Code; Claude upload:", output)
