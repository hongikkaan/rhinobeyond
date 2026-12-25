"""Rebuild the publication from a checkout without any generated inputs."""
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


def test_feature_declaration_sources(tmp_path):
    # Supply only authors' inputs and registration code. A blank build must work.
    sources = subprocess.check_output([
        "git", "ls-files", "--cached", "--others", "--exclude-standard",
        "src/**/*.py", "src/**/tool-declarations.md", "src/mcp/tool-types.ts", "src/runtime/beyond/connection_id.schema.json",
        "tests/integration/tool_registration.py",
    ], cwd=ROOT, text=True).splitlines()
    for relative in [*sources, COMPILER]:
        if not (ROOT / relative).is_file():
            continue
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)

    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)

    def build(*args):
        return subprocess.run(["node", str(tmp_path / COMPILER), *args], cwd=tmp_path,
                              env={**os.environ, "ALMOND_TEST_PYTHON": sys.executable},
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

    # Moving one complete tool between owners preserves both published files.
    name = "drawing_06-generate_plan_section"
    drawing = tmp_path / "src/mcp/drawing/tool-declarations.md"
    others, section = drawing.read_text(encoding="utf-8").split("### " + name + "\n")
    other = tmp_path / "src/mcp/alternate/tool-declarations.md"
    other.parent.mkdir()
    other.write_text("## drawing\n\n### " + name + "\n" + section, encoding="utf-8")
    duplicate = build()
    assert duplicate.returncode and "Duplicate declaration " + name in duplicate.stderr
    drawing.write_text(others.rstrip() + "\n", encoding="utf-8")
    moved = build("--check")
    assert moved.returncode == 0, moved.stderr
    other.unlink()
    # A feature may own operations from more than one public category.
    diagram = tmp_path / "src/mcp/diagram/tool-declarations.md"
    original = diagram.read_text(encoding="utf-8")
    diagram.write_text(original + "\n## drawing\n\n### " + name + "\n" + section, encoding="utf-8")
    combined = build("--check")
    assert combined.returncode == 0, combined.stderr
    diagram.write_text(original, encoding="utf-8")
    missing = build()
    assert missing.returncode and "Missing: " + name in missing.stderr

    # Published text cannot keep an unregistered tool alive.
    drawing.write_text(others + "### " + name + "\n" + section, encoding="utf-8")
    (tmp_path / "src/mcp/drawing/recipes.py").write_text("", encoding="utf-8")
    stale = build()
    assert stale.returncode and "Unregistered: drawing_02-get_recipe" in stale.stderr
