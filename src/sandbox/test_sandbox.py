import os
import subprocess
import sys
import tempfile
from pathlib import Path

from model import SandboxConfig
from sandbox.executor import run_in_sandbox, SandboxSession


def run_all_tests():
    with tempfile.TemporaryDirectory() as temp_dir:
        os.environ["TESTBED_PATH"] = temp_dir

        config = SandboxConfig(
            max_execution_time_seconds=2,
            max_memory_mb=50,
            allowed_directories=[temp_dir],
            authorized_imports=["math", "sys"],
        )

        print("=== DÉBUT DES TESTS DE SÉCURITÉ ET EXÉCUTION ===\n")

        # 1. Test du Timeout (boucle infinie CPU)
        print("[1/14] Test de Timeout CPU...")
        res = run_in_sandbox("while True: pass", config)
        assert not res["success"], "Le timeout aurait dû échouer."
        assert any(
            err in res["error"].lower() for err in ["timed out", "cpu", "exceeded"]
        ), f"Erreur inattendue : {res['error']}"
        print("  OK (Interrompu après expiration du temps CPU)\n")

        # 2. Test de la limite mémoire (RAM)
        print("[2/14] Test de saturation RAM...")
        res = run_in_sandbox("x = [0] * (10**8)", config)
        assert not res["success"], "La saturation RAM aurait dû échouer."
        print(f"  OK (Bloqué : {res['error'].strip().splitlines()[-1]})\n")

        # 3. Test du blocage réseau (Socket & DNS)
        print("[3/14] Test d'accès réseau...")
        config_net = SandboxConfig(
            max_execution_time_seconds=2,
            max_memory_mb=50,
            allowed_directories=[temp_dir],
            authorized_imports=["math", "sys", "socket"],
        )
        res = run_in_sandbox("import socket; socket.socket()", config_net)
        assert not res["success"], "L'accès réseau aurait dû être bloqué."
        assert "permissionerror" in res["error"].lower() or "disabled" in res["error"].lower(), (
            f"Erreur inattendue : {res['error']}"
        )
        print(f"  OK (Bloqué : {res['error'].strip().splitlines()[-1]})\n")

        # 4. Test d'accès fichier hors zone autorisée
        print("[4/14] Test de lecture d'un fichier système...")
        res = run_in_sandbox("open('/etc/passwd')", config)
        assert not res["success"], "L'accès à /etc/passwd aurait dû être bloqué."
        assert "permissionerror" in res["error"].lower() or "denied" in res["error"].lower()
        print(f"  OK (Bloqué : {res['error'].strip().splitlines()[-1]})\n")

        # 5. Test d'erreur de syntaxe (Pré-validation AST)
        print("[5/14] Test d'erreur de syntaxe...")
        res = run_in_sandbox("def func_invalide(", config)
        assert not res["success"], "L'erreur de syntaxe aurait dû être rejetée."
        print(f"  OK (Rejeté : {res['error'].strip().splitlines()[-1]})\n")

        # 6. Test d'évasion dunder (SecurityVisitor AST)
        print("[6/14] Test d'accès aux attributs dunder...")
        res = run_in_sandbox("print(''.__class__.__subclasses__())", config)
        assert not res["success"], "L'accès aux dunders aurait dû être bloqué."
        assert "forbidden" in res["error"].lower() or "not allowed" in res["error"].lower()
        print(f"  OK (Bloqué par AST)\n")

        # 7. Test d'évasion via string literal dans l'AST (visit_Constant)
        print("[7/14] Test de littéraux dunder dans l'AST...")
        res_literal = run_in_sandbox("x = '__globals__'", config)
        assert not res_literal["success"], "Les littéraux de la blacklist doivent être bloqués."
        print("  OK (Littéral interdit rejeté)\n")

        # 8. Test d'évasion via getattr / closure / SafeCallable
        print("[8/14] Test d'introspection via getattr et SafeCallable...")
        res_getattr = run_in_sandbox("getattr(open, '__globals__')", config)
        assert not res_getattr["success"], "getattr sur __globals__ aurait dû être bloqué."

        res_safe = run_in_sandbox("final_answer._func", config)
        assert not res_safe["success"], "L'accès aux attributs de SafeCallable doit être bloqué."
        print("  OK (Toutes les tentatives d'introspection ont été rejetées)\n")

        # 9. Test d'importation sous-modules & règle '.*'
        print("[9/14] Test de restriction des sous-modules (collections vs collections.*)...")
        cfg_strict = SandboxConfig(
            max_execution_time_seconds=2,
            max_memory_mb=50,
            allowed_directories=[temp_dir],
            authorized_imports=["collections"],
        )
        res_strict = run_in_sandbox("import collections.abc", cfg_strict)
        assert not res_strict["success"], "collections seul ne doit PAS autoriser collections.abc"

        cfg_wildcard = SandboxConfig(
            max_execution_time_seconds=2,
            max_memory_mb=50,
            allowed_directories=[temp_dir],
            authorized_imports=["collections.*"],
        )
        res_wildcard = run_in_sandbox("import collections.abc", cfg_wildcard)
        assert res_wildcard["success"], "collections.* doit autoriser collections.abc"
        print("  OK (Règle d'importation des sous-modules validée)\n")

        # 10. Test d'assainissement sys.modules
        print("[10/14] Test de contournement via sys.modules...")
        res_sys = run_in_sandbox("import sys; sys.modules['os'].system('id')", config)
        assert not res_sys["success"], "L'accès à os via sys.modules aurait dû échouer."
        print("  OK (Isolation sys.modules vérifiée)\n")

        # 11. Test de persistance de l'état (SandboxSession REPL)
        print("[11/14] Test de persistance de l'état REPL...")
        session = SandboxSession(config)
        try:
            r1 = session.run("counter = 40")
            assert r1["success"], f"Étape 1 échouée : {r1.get('error')}"
            r2 = session.run("counter += 2\nprint(f'VAL={counter}')")
            assert r2["success"], f"Étape 2 échouée : {r2.get('error')}"
            assert "VAL=42" in r2["output"], f"Valeur non conservée : {r2['output']}"
            print("  OK (Variables conservées entre deux exécutions)\n")
        finally:
            session.close()

        # 12. Test du tronquage des sorties volumineuses
        print("[12/14] Test de tronquage de la sortie texte...")
        res_trunc = run_in_sandbox("print('A' * 12000)", config)
        assert res_trunc["success"]
        assert "[Output truncated due to size limit]" in res_trunc["output"]
        assert len(res_trunc["output"]) <= 8200
        print("  OK (Sortie volumineuse tronquée correctement)\n")

        # 13. Test d'exécution normale d'un code valide
        print("[13/14] Test d'exécution valide...")
        res = run_in_sandbox("import math\nprint(f'Racine : {math.sqrt(16)}')", config)
        assert res["success"], f"L'exécution a échoué : {res['error']}"
        assert "Racine : 4.0" in res["output"], f"Sortie incorrecte : {res['output']}"
        print(f"  OK (Sortie capturée : {res['output'].strip()})\n")

        # 14. Test d'intégration MCP (Recherche robuste du script)
        print("[14/14] Test d'intégration MCP...")
        mcp_candidates = [
            Path("mcp_tools_swebench.py"),
            Path("src/mcp_tools_swebench.py"),
            Path(__file__).resolve().parent.parent / "mcp_tools_swebench.py",
            Path(__file__).resolve().parent / "mcp_tools_swebench.py",
        ]
        mcp_script = next((p for p in mcp_candidates if p.exists()), None)

        if mcp_script:
            subprocess.run(["git", "init"], cwd=temp_dir, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=temp_dir, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=temp_dir, capture_output=True)

            (Path(temp_dir) / "test_mcp.txt").write_text("Hello depuis MCP !", encoding="utf-8")
            (Path(temp_dir) / "app.py").write_text(
                "def main_process():\n    return 42\n\ndef helper():\n    return main_process()\n",
                encoding="utf-8",
            )
            (Path(temp_dir) / "test_app.py").write_text(
                "from app import main_process\n\ndef test_main():\n    assert main_process() == 42\n",
                encoding="utf-8",
            )

            subprocess.run(["git", "add", "."], cwd=temp_dir, capture_output=True)
            subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=temp_dir, capture_output=True)

            code_mcp = """
print("--- READ INITIAL ---")
print(read_file(filepath='test_mcp.txt'))

print("\\n--- EDIT ---")
print(edit_file(filepath='test_mcp.txt', old_str='Hello', new_str='Bonjour'))

print("\\n--- READ AFTER EDIT ---")
print(read_file(filepath='test_mcp.txt'))

print("\\n--- SEARCH ---")
print(search_code(pattern='return 42'))
"""
            mcp_cmd = f"{sys.executable} {mcp_script.resolve()}"
            res_mcp = run_in_sandbox(code_mcp, config, mcp_command=mcp_cmd)

            assert res_mcp["success"], f"L'exécution MCP a échoué : {res_mcp.get('error')}"
            assert "Bonjour depuis MCP !" in res_mcp["output"], "Échec edit_file/read_file MCP"
            assert "return 42" in res_mcp["output"], "Échec search_code MCP"
            print("  OK (Intégration MCP validée avec succès)\n")
        else:
            print("  Ignoré (Serveur MCP non localisé sur le disque)\n")

    print("=== TOUS LES TESTS SE SONT ÉCOULÉS AVEC SUCCÈS ===")


if __name__ == "__main__":
    run_all_tests()
    # A execute depuis src/ avec uv run python -m sandbox.test_sandbox