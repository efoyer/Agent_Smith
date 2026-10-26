# Sandbox Python — Guide d'intégration pour le pôle LLM

Ce module fournit un exécuteur de code Python totalement isolé pour l'agent LLM. Il prend en charge la pré-validation statique (AST), la gestion des ressources système, le filtrage du système de fichiers et le blocage réseau.

---

## 1. Importation et Signature

```python
from model import SandboxConfig
from sandbox.executor import run_in_sandbox

# Signature
def run_in_sandbox(code: str, config: SandboxConfig) -> dict: ...
```

---

## 2. Configuration (`SandboxConfig`)

Tu dois instancier un objet `SandboxConfig` pour définir les contraintes appliquées à chaque exécution de code.

```python
from model import SandboxConfig

config = SandboxConfig(
    max_execution_time_seconds=2,  # Limite de temps d'exécution
    max_memory_mb=50,             # Limite de mémoire RAM imposée au sous-processus
    allowed_directories=["/tmp/agent_workspace"],  # Dossiers autorisés pour la lecture/écriture de fichiers
    authorized_imports=["math", "json", "re"]       # Modules Python qu'il est autorisé d'importer
)
```

---

## 3. Contrat d'Interface (Format de Retour)

La fonction `run_in_sandbox` retourne systématiquement un dictionnaire structuré selon trois clés : `success`, `output` et `error`.

### En cas de succès (`success: True`)

Le code s'est exécuté sans lever d'exception et dans les limites allouées. `output` contient la capture exacte de `stdout` (les `print`).

```python
{
    "success": True,
    "output": "Racine carrée : 4.0\n"
}
```

### En cas d'échec (`success: False`)

L'échec peut provenir d'une erreur de syntaxe, d'une violation de politique de sécurité ou d'une erreur à l'exécution. `error` contient le message explicatif ou la trace d'exception, et `output` contient les éventuels `print` exécutés avant le plantage.

```python
{
    "success": False,
    "output": "Début de la séquence...\n",
    "error": "PermissionError: Access denied for path '/etc/passwd'..."
}
```

---

## 4. Règles de Sécurité & Limitations à transmettre au Prompt Système

Si le LLM génère du code qui enfreint l'une de ces règles, le sandbox rejettera l'exécution. Il est fortement recommandé de préciser ces contraintes dans le **Prompt Système** de l'agent :

* **Réseau** : Aucun accès réseau n'est possible (`socket` est désactivé).
* **Fichiers** : L'utilisation de `open()` est strictly restreinte aux sous-dossiers spécifiés dans `allowed_directories`. Tout chemin hors zone lève une `PermissionError`.
* **Imports** : Seuls les modules déclarés dans `authorized_imports` peuvent être importés. Tout autre import lève une `ImportError`.
* **Introspection interdite (AST)** : L'accès direct aux attributs dunder sensibles (`__subclasses__`, `__globals__`, `__code__`, `__builtins__`, `__base__`, `__class__`, `__mro__`) est bloqué statiquement avant exécution.
* **Impression des résultats** : La valeur de retour finale doit impérativement être affichée avec `print()` pour apparaître dans la clé `"output"`.

---

## 5. Schéma JSON pour Function Calling / Tool Definition

Si tu utilises une API avec gestion native des outils (OpenAI, Gemini, Anthropic), voici la spécification de la fonction à enregistrer auprès du LLM :

```json
{
  "name": "run_python_code",
  "description": "Exécute un script Python dans un environnement sandbox sécurisé et renvoie les affichages standard (stdout).",
  "parameters": {
    "type": "object",
    "properties": {
      "code": {
        "type": "string",
        "description": "Le code Python complet à exécuter. Utiliser print() pour afficher le résultat."
      }
    },
    "required": ["code"]
  }
}
```

---

## 6. Intégration dans la Boucle ReAct (Gestion des Erreurs)

Lors de la réception du dictionnaire de retour du sandbox, voici la logique recommandée pour la boucle de l'agent :

```python
res = run_in_sandbox(code_genere_par_llm, config)

if res["success"]:
    # 1. Transmettre res["output"] au LLM pour qu'il formule sa réponse finale
    agent_feed_observation(f"Résultat d'exécution :\n{res['output']}")
else:
    # 2. Transmettre res["error"] au LLM pour qu'il analyse la faute et tente de la corriger
    agent_feed_observation(f"Erreur d'exécution :\n{res['error']}\nAdapte ton code pour corriger cette erreur.")
```