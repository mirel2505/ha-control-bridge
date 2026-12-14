"""Keep the explicit Docker COPY manifest aligned with local Python imports."""
import ast
import shlex
import unittest
from pathlib import Path


def check_manifest(app):
    local = {p.stem for p in app.glob("*.py")}
    copies = []
    for line in (app / "Dockerfile").read_text(encoding="utf-8").splitlines():
        words = shlex.split(line)
        if words and words[0] == "COPY" and words[-1] == "/app/" and not words[1].startswith("--"):
            copies.extend(words[1:-1])
    if not copies or len(copies) != len(set(copies)):
        raise AssertionError("Missing or duplicate app COPY entries")
    if any(not (app / name).is_file() for name in copies):
        raise AssertionError("COPY references a missing source file")
    packaged = {Path(name).stem for name in copies if name.endswith(".py")}
    required = {"main", "bridge", "mcp_server", "source_documents", "visual_data"}
    if not required <= packaged or "index.html" not in copies:
        raise AssertionError("Missing required Bridge runtime module or panel")
    missing = set()
    for module in packaged:
        tree = ast.parse((app / (module + ".py")).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                dependencies = {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                dependencies = {node.module.split(".")[0]}
            else:
                continue
            missing.update((module, dependency) for dependency in dependencies & local - packaged)
    if missing:
        raise AssertionError("Unpackaged local imports: " + repr(sorted(missing)))


class DockerPackagingTests(unittest.TestCase):
    def test_explicit_runtime_copy_manifest(self):
        check_manifest(Path(__file__).resolve().parents[1] / "ha_control_bridge")


if __name__ == "__main__":
    unittest.main()
