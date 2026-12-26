"""Rebuild the packaged contracts from the single root tool declaration file."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
COMPILER = Path("tests/integration/compile_tool_contracts.cjs")
DOCUMENT = Path("TOOL-DECLARATIONS-CURRENT.md")
PACKAGE = Path("src/mcp/public_contract_data.json")


def test_root_declaration_source(tmp_path):
    # Supply only the single root declaration and registration code. A blank build must work.
    sources = subprocess.check_output([
        "git", "ls-files", "--cached", "--others", "--exclude-standard",
        "src/**/*.py", "TOOL-DECLARATIONS-CURRENT.md", "src/runtime/beyond/connection_id.schema.json",
        "tests/integration/tool_registration.py", "src/mcp/profiles/construction_system/manifest.json",
    ], cwd=ROOT, text=True).splitlines()
    for relative in [*sources, COMPILER]:
        if not (ROOT / relative).is_file():
            continue
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)

    # Static discovery also works before installing server or database dependencies.
    registration = subprocess.check_output([
        sys.executable, "-I", "-S", "-B", str(tmp_path / "tests/integration/tool_registration.py"),
    ], cwd=tmp_path)
    scopes = json.loads(registration)
    assert scopes["document"]["scene_04-get"]
    assert scopes["document"]["script_03-get_execution"]
    assert scopes["management"]["connect_02-session"] == "connect"
    assert not (tmp_path / PACKAGE).exists()

    def build(*args):
        return subprocess.run(["node", str(tmp_path / COMPILER), *args], cwd=tmp_path,
                              env={**os.environ, "RHINOBEYOND_TEST_PYTHON": sys.executable},
                              capture_output=True, text=True, encoding="utf-8")

    result = build()
    assert result.returncode == 0, result.stderr
    for artifact in (DOCUMENT, PACKAGE):
        assert (tmp_path / artifact).read_text(encoding="utf-8") == (ROOT / artifact).read_text(encoding="utf-8")

    published = (tmp_path / DOCUMENT).read_text(encoding="utf-8")
    package = json.loads((tmp_path / PACKAGE).read_text(encoding="utf-8"))
    assert package["source_sha256"] == sha256(published.encode("utf-8")).hexdigest()

    # A handler rename updates the packaged lookup directly from its feature.
    module = tmp_path / "src/mcp/drawing/tools.py"
    original_module = module.read_text(encoding="utf-8")
    module.write_text(original_module.replace("def plan_section(", "def renamed_section("), encoding="utf-8")
    renamed = build()
    assert renamed.returncode == 0, renamed.stderr
    renamed_package = json.loads((tmp_path / PACKAGE).read_text(encoding="utf-8"))
    names = renamed_package["operations"]
    assert names["renamed_section"] == "drawing_06-generate_plan_section" and "plan_section" not in names
    assert renamed_package["tools"] == package["tools"]
    module.write_text(original_module, encoding="utf-8")
    restored = build()
    assert restored.returncode == 0, restored.stderr

    # Duplicate, missing, and unregistered declarations must fail compilation.
    name = "drawing_06-generate_plan_section"
    doc = tmp_path / DOCUMENT
    original_doc = doc.read_text(encoding="utf-8")
    marker = "### " + name + "\n"
    before, after = original_doc.split(marker, 1)
    section = after.split("\n## ", 1)[0]
    doc.write_text(original_doc + "\n## drawing\n\n" + marker + section, encoding="utf-8")
    duplicate = build()
    assert duplicate.returncode and "Duplicate declaration " + name in duplicate.stderr

    remainder = after[len(section):]
    doc.write_text(before.rstrip() + remainder, encoding="utf-8")
    missing = build()
    assert missing.returncode and "Missing: " + name in missing.stderr

    doc.write_text(original_doc, encoding="utf-8")
    (tmp_path / "src/mcp/drawing/recipes.py").write_text("", encoding="utf-8")
    stale = build()
    assert stale.returncode and "Unregistered: drawing_02-get_recipe" in stale.stderr
