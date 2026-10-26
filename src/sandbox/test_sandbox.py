import os
import sys
import tempfile
from pathlib import Path

from model import SandboxConfig
from .executor import run_in_sandbox


def run_all_tests():
    # Création d'un dossier temporaire pour simuler la zone autorisée
    with tempfile.TemporaryDirectory() as temp_dir:
        # Configurer l'environnement pour que le serveur MCP sache où travailler
        os.environ["TESTBED_PATH"] = temp_dir

        config = SandboxConfig(
            max_execution_time_seconds=2,
            max_memory_mb=50,
            allowed_directories=[temp_dir],
            authorized_imports=["math"],
        )

        print("=== DÉBUT DES TESTS DE SÉCURITÉ ET MCP ===\n")

        # 1. Test du Timeout (boucle infinie)
        print("[1/8] Test de Timeout...")
        res = run_in_sandbox("while True: pass", config)
        assert not res["success"], "Le timeout aurait dû échouer."
        assert "timed out" in res["error"].lower(), f"Erreur inattendue : {res['error']}"
        print("  OK (Interrompu après expiration du délai)\n")

        # 2. Test de la limite mémoire (RAM)
        print("[2/8] Test de saturation RAM...")
        res = run_in_sandbox("x = [0] * (10**8)", config)
        assert not res["success"], "La saturation RAM aurait dû échouer."
        print(f"  OK (Bloqué : {res['error']})\n")

        # 3. Test du blocage réseau
        print("[3/8] Test d'accès réseau...")
        res = run_in_sandbox("import socket; socket.socket()", config)
        assert not res["success"], "L'accès réseau aurait dû être bloqué."
        print(f"  OK (Bloqué : {res['error']})\n")

        # 4. Test d'accès fichier hors zone autorisée
        print("[4/8] Test de lecture d'un fichier système...")
        res = run_in_sandbox("open('/etc/passwd')", config)
        assert not res["success"], "L'accès à /etc/passwd aurait dû être bloqué."
        print(f"  OK (Bloqué : {res['error']})\n")

        # 5. Test d'erreur de syntaxe (Pré-validation AST)
        print("[5/8] Test d'erreur de syntaxe...")
        res = run_in_sandbox("def func_invalide(", config)
        assert not res["success"], "L'erreur de syntaxe aurait dû être rejetée."
        print(f"  OK (Rejeté : {res['error'].strip().splitlines()[-1]})\n")

        # 6. Test d'évasion dunder (SecurityVisitor)
        print("[6/8] Test d'accès aux attributs dunder...")
        res = run_in_sandbox("print(''.__class__.__subclasses__())", config)
        assert not res["success"], "L'accès aux dunders aurait dû être bloqué."
        print(f"  OK (Bloqué : {res['error']})\n")

        # 7. Test d'exécution normale d'un code valide
        print("[7/8] Test d'exécution valide...")
        res = run_in_sandbox("import math\nprint(f'Racine : {math.sqrt(16)}')", config)
        assert res["success"], f"L'exécution a échoué : {res['error']}"
        assert "Racine : 4.0" in res["output"], f"Sortie incorrecte : {res['output']}"
        print(f"  OK (Sortie capturée : {res['output'].strip()})\n")

# 8. Test d'intégration MCP (Couverture 100% - 9/9 outils)
        print("[8/8] Test d'intégration MCP (Couverture des 9 outils)...")

        import subprocess

        # Configuration d'un dépôt Git temporaire pour tester get_patch()
        subprocess.run(["git", "init"], cwd=temp_dir, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=temp_dir, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=temp_dir, capture_output=True)

        # Création des fichiers source et de test
        (Path(temp_dir) / "test_mcp.txt").write_text("Hello depuis MCP !", encoding="utf-8")
        (Path(temp_dir) / "app.py").write_text(
            "def main_process():\n    return 42\n\ndef helper():\n    return main_process()\n",
            encoding="utf-8",
        )
        (Path(temp_dir) / "test_app.py").write_text(
            "from app import main_process\n\ndef test_main():\n    assert main_process() == 42\n",
            encoding="utf-8",
        )

        # Commit initial pour que `get_patch` ait une référence de comparaison
        subprocess.run(["git", "add", "."], cwd=temp_dir, capture_output=True)
        subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=temp_dir, capture_output=True)

        # Script Python testant l'intégralité des 9 outils MCP
        code_mcp = """
# 1. read_file
print("--- 1. READ ---")
print(read_file(filepath='test_mcp.txt'))

# 2. edit_file (génère une modification visible pour git diff)
print("\\n--- 2. EDIT ---")
print(edit_file(filepath='test_mcp.txt', old_str='Hello', new_str='Bonjour'))

# 3. list_files
print("\\n--- 3. LIST FILES ---")
print(list_files(directory='.', pattern='*.py'))

# 4. search_function_or_class_definition_in_code
print("\\n--- 4. SEARCH DEF ---")
print(search_function_or_class_definition_in_code(name='main_process'))

# 5. search_code (recherche textuelle globale)
print("\\n--- 5. SEARCH CODE ---")
print(search_code(pattern='return 42'))

# 6. find_references (recherche des utilisations d'un symbole)
print("\\n--- 6. FIND REFERENCES ---")
print(find_references(name='main_process', filepath='app.py', line=1))

# 7. run_command
print("\\n--- 7. RUN COMMAND ---")
print(run_command(command='echo "Cmd OK"', workdir='.'))

# 8. run_tests (exécute pytest)
print("\\n--- 8. RUN TESTS ---")
print(run_tests())

# 9. get_patch (récupère le git diff généré par edit_file)
print("\\n--- 9. GET PATCH ---")
print(get_patch())
"""

        mcp_cmd = f"{sys.executable} mcp/mcp_tools_swebench.py"
        res = run_in_sandbox(code_mcp, config, mcp_command=mcp_cmd)

        assert res["success"], f"L'exécution MCP a échoué : {res.get('error')}"

        # Assertions sur les résultats des outils
        assert "Bonjour depuis MCP !" in res["output"], "Échec read_file / edit_file"
        assert "app.py" in res["output"], "Échec list_files"
        assert "main_process" in res["output"], "Échec search_function_or_class_definition_in_code"
        assert "return 42" in res["output"], "Échec search_code"
        assert "Cmd OK" in res["output"], "Échec run_command"
        assert "diff --git" in res["output"], "Échec get_patch"

        print("  OK (Les 9 outils MCP ont tous été exécutés avec succès !)\n")
if __name__ == "__main__":
    run_all_tests()
    # A execute depuis src/ avec python3 -m sandbox.test_sandbox