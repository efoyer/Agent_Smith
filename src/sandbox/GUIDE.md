# Comprendre et utiliser la sandbox

Cette version reprend les quatre modules existants. Elle utilise Python 3.10,
la bibliothèque standard pour les protections et le SDK `mcp` pour le protocole.
Elle renforce une sandbox Python pédagogique ; elle ne garantit pas le
confinement de Python arbitraire et hostile face à un attaquant déterminé.

## Démarrer

Depuis la racine du dépôt, avec `uv` installé :

```sh
uv sync --locked
mkdir -p /tmp/agent
uv run sandbox
uv run sandbox sandbox_template.json --code 'import math; print(math.sqrt(16))'
uv run sandbox --manual
```

Les répertoires autorisés doivent exister pour y écrire. La sandbox ne crée pas
`/testbed`. Un chemin relatif désigne le répertoire de travail du processus,
pas automatiquement `/tmp/agent`. Utiliser des chemins absolus dans le code LLM
évite cette ambiguïté.

La session interactive conserve les variables. Pour un bloc, terminer par une
ligne vide :

```text
>>> counter = 40
>>> counter += 2
>>> print(counter)
42
>>> for i in range(3):
...     print(i)
...
0
1
2
>>> final_answer("def answer(): return 42")
[Final Answer] def answer(): return 42
>>> exit
```

`final_answer()` arrête l'entrée courante et renvoie la réponse à l'appelant.
Le REPL reste ouvert pour expérimenter ; c'est à la boucle d'agent de s'arrêter
quand elle reçoit une clé `final_answer`.

## Le trajet d'une exécution

```mermaid
sequenceDiagram
    participant A as Agent ou CLI
    participant S as SandboxSession
    participant W as Worker Python
    participant M as Serveur MCP
    A->>S: run(code)
    S->>W: Message JSON
    W->>W: AST, compilation, exec dans le namespace persistant
    W-->>S: stdout/stderr bornés, au fil de l'exécution
    opt Appel d'un outil
        W->>S: Nom et arguments JSON
        S->>M: Requête MCP
        M-->>S: Résultat ou erreur
        S-->>W: Réponse JSON
    end
    W-->>S: Résultat ou final_answer
    S-->>A: Dictionnaire
```

Le client MCP appartient à la session de sandbox mais fonctionne dans le
processus superviseur. Le code LLM tourne dans un processus créé avec `spawn`.
Il ne reçoit que des wrappers d'outils, jamais la session MCP ou ses connexions.
Cette séparation permet de bloquer le réseau du worker tout en conservant le
transport HTTP, et d'exclure l'attente des outils du timeout Python.

## `cli.py` : lire, exécuter, afficher

`load_config()` lit le JSON puis appelle `validate_config()` dans `security.py`.
Cette fonction utilise le modèle `SandboxConfig` fourni par le sujet, sans
modifier `model.py`, et ajoute les contrôles propres à la sandbox : limites
entières strictement positives et rejet des clés inconnues. `SandboxSession`
revalide également les instances reçues avant de démarrer un processus, y
compris celles modifiées par affectation ou par `model_copy(update=...)`.
Si le modèle a déjà converti une valeur lors de sa construction (par exemple
`True` en `1`), la sandbox reçoit la valeur convertie. Le chargement JSON est
contrôlé avant cette conversion et refuse les booléens, chaînes et flottants
pour les limites.

`main()` choisit une commande stdio ou une URL HTTP, crée une session et la ferme
avec `with`. Les deux options MCP sont mutuellement exclusives.

`run_cli()` utilise `codeop.compile_command()` pour détecter les blocs incomplets.
Cette compilation dans la CLI sert seulement à reconnaître la saisie : aucun
code utilisateur n'y est exécuté. L'analyse et l'exécution ont lieu dans le worker.
`_display()` affiche aussi les erreurs, stderr et la réponse finale.

## `executor.py` : séparer et surveiller

`SandboxSession` représente un namespace persistant. `run_in_sandbox()` crée une
session temporaire pour un seul appel. Les deux interfaces utilisent les mêmes
protections.

1. **Initialisation** : le worker crée son groupe de processus, efface son
   environnement, précharge les imports de confiance, puis pose `RLIMIT_AS`.
   Cette limite porte sur la mémoire virtuelle totale du worker, pas seulement
   sur les objets Python ni exactement sur la RAM résidente. Une valeur trop
   petite peut empêcher son démarrage.
2. **Communication** : `_send_json()` et `_recv_json()` utilisent exclusivement
   `send_bytes()` et `recv_bytes()`, avec une taille maximale de 2 Mo par message.
   `Connection.recv()` reconstruit automatiquement du pickle : il ne faut pas
   l'utiliser pour recevoir des données d'un processus non fiable.
3. **Exécution** : l'AST est vérifié dans le worker, puis le code est compilé et
   exécuté dans le même dictionnaire à chaque entrée. L'analyse AST ne peut donc
   pas bloquer directement l'agent et compte dans le délai d'exécution.
4. **Sorties** : `BoundedOutput.write()` transmet des fragments bornés au parent,
   qui conserve au maximum 8 000 caractères par flux. Au-delà, il garde les
   4 000 premiers et les 4 000 derniers caractères, séparés par un marqueur
   de troncature ajouté à cette limite. Les erreurs suivent la même règle.
   Le tampon reste borné et les dernières écritures actualisent la fin conservée.
   Le parent conserve les sorties déjà reçues même s'il doit tuer une boucle infinie.
5. **Timeout** : le parent mesure le temps avec `time.monotonic()`. Il tue le
   worker à l'expiration, même si le code intercepte `BaseException`. Le temps
   passé dans les appels MCP est ajouté au délai restant. Les outils ont leur
   propre timeout de transport, de 120 secondes par requête.
6. **Fermeture** : `close()` est idempotente, tue le worker, attend sa fin et
   ferme les descripteurs. Il ne tue le groupe du worker que si son identifiant
   correspond bien au PID de celui-ci ; tuer aveuglément son groupe avant
   `setsid()` pouvait aussi tuer l'agent.

Après un timeout, une mort du worker ou une exception de contrôle, la session
est fermée. Son état est perdu : recréer une session explicitement. Une erreur
Python ordinaire ne détruit pas la session.

`FinalAnswerException` est un signal interne : `final_answer(value)` convertit
l'argument en texte, capture la réponse et interrompt l'entrée. La réponse est
limitée à 128 000 caractères ; dépasser cette taille donne une erreur explicite.
`KeyboardInterrupt` et `SystemExit` sont retransmis au processus appelant, comme
le demande le sujet, plutôt que transformés en observations ordinaires.

## `security.py` : comprendre les différentes barrières

Les protections s'additionnent ; aucune n'est présentée comme une preuve
complète de sécurité.

- **`SecurityVisitor`** vérifie les accès directs dans l'AST. Les noms internes
  et les attributs privés (`_...`, `__...`) sont refusés, ainsi que les attributs
  de frames/générateurs/coroutines. Les chaînes sont laissées intactes :
  `"__globals__"` peut être une donnée, tandis qu'un accès à cet attribut est
  interdit.
- **`check_attribute()`** applique la même règle aux noms construits à
  l'exécution pour `getattr`, `setattr`, `delattr` et `hasattr`. Il exige un vrai
  `str`, pour qu'une sous-classe ne puisse pas falsifier le contrôle.
- **`SafeCallable`** cache les références capturées par les wrappers : fonction
  native `open`, callbacks MCP et callback de réponse finale. Il évite de
  publier directement leurs attributs internes.
- **Les builtins sont une allowlist** : les fonctions utiles aux algorithmes
  restent disponibles, mais pas `eval`, `exec`, `compile`, `globals`, `locals`,
  `vars`, `input` ou `breakpoint`. Les classes Python et exceptions courantes
  restent utilisables.
- **`ModuleView`** filtre les modules importés sans modifier `sys.modules`.
  Un sous-module exposé par un module doit lui aussi être autorisé. `sys`,
  lorsqu'il est explicitement autorisé, expose seulement quelques informations
  et `exit`, jamais `modules`, les frames ou les hooks du runtime. Les
  primitives système telles que `os`, `ctypes`, `subprocess` et `signal`
  restent interdites même si elles apparaissent dans la configuration.
- **Le formatage est contrôlé** : `str.format` et `format_map` sont bloqués car
  leur moteur peut traverser des attributs sans appeler notre `getattr`.
  Utiliser des f-strings. `operator.attrgetter`, `operator.methodcaller` et
  `string.Formatter.get_field` reçoivent des contrôles équivalents.
  `functools.update_wrapper` et `wraps` sont refusés car leurs paramètres
  permettent aussi de copier des attributs internes vers un objet utilisateur.
- **`FilePolicy.open()`** résout le chemin et vérifie son appartenance aux
  racines autorisées. Il ouvre ensuite chaque composant par descripteur relatif
  avec `O_NOFOLLOW` pour refuser un lien symbolique substitué pendant
  l'ouverture. Un lien résolu à l'extérieur est refusé dès la validation.
  Les descripteurs numériques, les openers personnalisés, les fichiers spéciaux
  et les FIFO sont refusés. Seuls les fichiers ordinaires sont ouverts.
- **Le hook d'audit** refuse les ouvertures indirectes (`io.open` et
  `pathlib.Path.open`, par exemple) : utiliser le `open()` de la sandbox,
  qui contrôle aussi les fichiers spéciaux et les courses aux symlinks.
  Il contrôle également les sockets, les sous-processus et l'exécution
  dynamique. Le remplacement des fonctions principales de `socket` constitue
  une couche supplémentaire. Ces modifications restent dans le worker.

Les modules autorisés sont du code de confiance sélectionné par le développeur.
Leurs racines sont préchargées avant l'activation des restrictions. `package.*`
autorise aussi les sous-modules, chargés à la demande. Le chargement d'une
bibliothèque autorisée suspend les contrôles d'audit : son initialisation et
ses dépendances sont donc du code de confiance. Ne jamais autoriser un package
que le code LLM peut modifier. `collections.abc` est préchargé pour les usages
habituels. Les dépendances
internes des modules sont chargées normalement, sans les rendre accessibles au
code LLM. Les imports relatifs et `from ... import *` sont refusés.

## `mcp_client.py` : parler au serveur et décrire ses outils

`MCPClient` fait tourner une boucle `asyncio` dans un thread dédié. Le SDK est
asynchrone ; le worker et l'agent utilisent une API synchrone. `_submit()` relie
les deux avec `run_coroutine_threadsafe()`, attend le résultat avec un timeout
et annule la requête en cas de dépassement.

`_lifecycle()` ouvre et ferme le transport et la session dans la **même tâche**.
Cela respecte le cycle de vie des contextes asynchrones du SDK. Les erreurs de
connexion sont rendues à l'appelant et les attentes sont bornées.

Le serveur annonce ses capacités. Les outils sont découverts avec pagination ;
leurs noms, descriptions et schémas servent à produire le manuel. Un nom
incompatible avec Python ou réservé, comme `final_answer`, reçoit un alias
`mcp_tool_...`, indiqué dans le manuel. Le serveur ne peut donc pas remplacer
le builtin de réponse finale. Les arguments nommés sont préférables ; les
arguments positionnels suivent l'ordre des propriétés du schéma.

Les résultats d'outils sont du texte. Au-delà de 64 000 caractères, les
32 000 premiers et les 32 000 derniers sont conservés, avec un marqueur
explicite au milieu, ajouté à cette limite. Les contenus structurés sont inclus en JSON. Une réponse
MCP `isError` devient une erreur d'exécution, pour éviter de présenter une
opération échouée comme un succès.

Les ressources et prompts sont accessibles par :

```python
print(mcp_list_resources())
print(mcp_list_resource_templates())
print(mcp_read_resource("docs://usage"))
print(mcp_list_prompts())
# Nom et arguments à adapter au serveur connecté :
print(mcp_get_prompt("greet", {"name": "Alice"}))
```

Les fonctions `list` renvoient des listes ; les lectures et prompts renvoient
des dictionnaires. Une réponse dépassant 200 000 caractères JSON donne une
erreur explicite. Le manuel complet est également borné : un serveur produisant
plus de 128 000 caractères de documentation est refusé à l'initialisation.

## Brancher MCP et récupérer le manuel

Les points d'entrée à la racine délèguent aux serveurs existants dans `src/`.
La commande stdio est découpée avec `shlex.split()`, sans shell :

```sh
uv run sandbox --mcp-stdio "python mcp_tools_mbpp.py" sandbox_template.json
uv run sandbox --mcp-stdio "python mcp_tools_swebench.py" --manual
```

Pour HTTP, démarrer ton serveur dans un autre terminal :

```sh
uv run python mcp_tools_mbpp.py --transport streamable-http
uv run sandbox --mcp-server http://127.0.0.1:8000/mcp
```

L'environnement transmis au serveur stdio contient `PATH`, `LANG`, `LC_ALL` et
`TESTBED_PATH` lorsqu'ils sont définis, ainsi que les variables usuelles choisies
par le SDK MCP (par exemple `HOME`). Il ne reçoit pas l'ensemble des variables
d'API de l'agent. `TESTBED_PATH` configure le dépôt vu par les outils SWE-bench.
Les variables de connexion Docker (`DOCKER_HOST`, `DOCKER_CONTEXT`,
`DOCKER_CONFIG`, `DOCKER_TLS_VERIFY`, `DOCKER_CERT_PATH`, `XDG_RUNTIME_DIR`)
sont aussi transmises pour les serveurs démarrés via `docker run`, notamment
avec un démon rootless.

## Serveurs dans Docker

Construire les deux images **depuis la racine du dépôt**, avec Docker démarré :

```sh
docker build -f src/mcp/Dockerfile.stdio -t agent-smith-mcp:stdio .
docker build -f src/mcp/Dockerfile.http -t agent-smith-mcp:http .
```

Les images utilisent Python 3.10 et installent le SDK MCP et pytest avec uv.
Elles démarrent les outils SWE-bench par défaut. Pour MBPP en stdio :

```sh
uv run sandbox --mcp-stdio "docker run --rm --init -i agent-smith-mcp:stdio python mcp_tools_mbpp.py" --code "print(run_tests('def f(): return 42', ['assert f() == 42']))"
```

`-i` garde stdin ouvert ; ne pas ajouter `-t`, qui perturbe le protocole MCP.
Pour SWE-bench en HTTP, monter le dépôt à examiner dans `/testbed` :

```sh
docker run --rm --init -d --name smith-mcp-http -p 127.0.0.1:8000:8000 --mount type=bind,src=/absolute/path/to/task-repo,dst=/testbed agent-smith-mcp:http
uv run sandbox --mcp-server http://127.0.0.1:8000/mcp
docker stop smith-mcp-http
```

Le dépôt monté doit être celui de la tâche. Les dépendances spécifiques à une
tâche SWE-bench ne sont pas incluses dans ces images génériques : utiliser
l'environnement fourni par la tâche pour son évaluation. Ces exemples ne
remplacent pas la gestion du cycle de vie des conteneurs par l'agent SWE-bench.
`--rm` supprime un conteneur lorsqu'il s'arrête ; arrêter explicitement tout
conteneur HTTP lancé en arrière-plan après utilisation.

Tests réels des quatre combinaisons (MBPP/SWE-bench × stdio/HTTP), après build :

```sh
RUN_DOCKER_TESTS=1 uv run python -m unittest sandbox.test_docker -v
```

Ces tests utilisent des conteneurs temporaires avec nettoyage explicite,
vérifient appels d'outils, ressources, prompts et récupération d'un patch Git.

Depuis l'agent :

```python
from model import SandboxConfig
from sandbox import SandboxSession

# Dans un script, protéger le point d'entrée par if __name__ == "__main__":
with SandboxSession(SandboxConfig()) as session:
    system_prompt = session.manual  # À inclure dans le prompt de l'agent.
    observation = session.run("print(6 * 7); final_answer('42')")
    if observation["success"] and "final_answer" in observation:
        solution = observation["final_answer"]
```

Exemple de résultat :

```json
{
  "success": true,
  "output": "42\n",
  "stderr": "",
  "error": null,
  "final_answer": "42"
}
```

En cas d'échec, `success` vaut `false` et `error` explique la cause. Les sorties
partielles restent présentes. Un timeout ajoute `timed_out: true`. Le code source
est limité à 128 000 caractères avant d'être envoyé au worker.

## Vérifier les exigences du sujet

| Exigence de V.2 | Où la retrouver |
| --- | --- |
| CLI et REPL persistant | `cli.py`, `SandboxSession` |
| Configuration Pydantic + JSON | `SandboxConfig`, `sandbox_template.json` |
| Imports, builtins, fichiers, réseau | `security.py` |
| Temps et mémoire | Supervision parent + `RLIMIT_AS` |
| `final_answer` indépendant de MCP | Namespace du worker |
| Propagation des exceptions de contrôle | Statuts IPC puis exceptions dans `run()` |
| Serveur MCP inconnu, stdio et HTTP | Découverte dynamique dans `MCPClient` |
| Outils, ressources et prompts | Wrappers découverts et helpers `mcp_*` |
| Manuel dynamique pour le LLM | `session.manual`, `sandbox_manual()`, `--manual` |
| Serveurs à la racine | `mcp_tools_mbpp.py`, `mcp_tools_swebench.py` |

Ce tableau concerne la sandbox. Il ne valide pas toute la conformité du projet :
la boucle d'agent existante doit encore utiliser une session persistante,
incorporer le manuel et terminer sur la clé `final_answer`. L'extraction des
réponses LLM et la détection des erreurs de syntaxe/lint après édition relèvent
de l'orchestrateur et des outils d'édition, pas de cet exécuteur.

## Limites à savoir expliquer en soutenance

Un processus séparé protège l'état Python du parent et permet de tuer du code
bloquant. Il conserve néanmoins les droits système de l'utilisateur qui le lance.
Les filtres AST, proxies et hooks Python ne constituent pas une isolation noyau.
La documentation Python précise elle-même que `sys.addaudithook()` n'est pas un
mécanisme de sandbox sécurisé.

La liste d'imports doit rester sous ton contrôle : autoriser une nouvelle
bibliothèque nécessite d'examiner ses API publiques, ses effets lors de l'import
et ses possibilités d'accès natif. Les hooks ne couvrent pas toutes les lectures
de métadonnées, tous les appels natifs ou toutes les attaques par introspection.
Ne pas ajouter arbitrairement des bibliothèques à effets système. Le filtre
`open()` ne constitue pas une protection contre un autre processus de confiance
qui modifie simultanément les racines autorisées, ni contre les liens physiques
créés à l'avance vers un fichier sensible. Utiliser des répertoires dédiés.

Les outils MCP agissent hors du worker. Un `run_command` ou un `run_tests` du
serveur conserve les droits du serveur et peut exécuter du code arbitraire.
Pour des tâches réellement non fiables, exécuter l'ensemble sous un utilisateur
dédié, dans un conteneur/une VM sans secrets, avec des montages limités et une
politique réseau système. Les protections de cette version restent en Python
standard, conformément au sujet ; cette isolation de déploiement est une couche
supplémentaire.

L'implémentation cible Linux/POSIX (`resource`, `setsid`, `O_NOFOLLOW`). La mémoire
et les sorties des processus lancés par les outils MCP ne sont pas bornées par
la limite du worker. `max_memory_mb` doit inclure le runtime et les imports.
Les fonctions de bibliothèques qui compilent/évaluent du code dynamiquement,
comme certaines constructions de `typing`, peuvent être refusées.

## Tester

```sh
uv run python -m unittest sandbox.test_sandbox -v
```

Si l'environnement est déjà installé, depuis la racine du dépôt :

```sh
PYTHONPATH=src .venv/bin/python -m unittest sandbox.test_sandbox -v
```

Le dossier local `src/mcp` contient les Dockerfiles, pas le SDK Python MCP.
Avec un interpréteur sans le SDK, il peut néanmoins être détecté comme un
namespace `mcp` : sa présence ne garantit pas que `ClientSession` soit importable.
Les tests vérifient les imports du SDK et ignorent les huit tests MCP s'il est
absent. Utiliser l'interpréteur du projet pour exécuter toute la suite.

Les tests couvrent les variables persistantes, les imports stricts et imbriqués,
les accès directs/dynamiques aux attributs, les fichiers et symlinks, les FIFO,
les sorties bornées, la mémoire, les boucles infinies et les exceptions de
contrôle. Un petit serveur MCP local vérifie découverte, alias, erreurs,
troncature, ressources, templates, prompts et transports stdio/HTTP. Le test HTTP
nécessite de pouvoir ouvrir un port sur `127.0.0.1`.

Ces tests sont des régressions concrètes, pas une preuve d'absence de toute faille.
Les modifications de la sandbox et cette explication ont été réalisées avec une
aide IA ; relire et expérimenter les exemples pour pouvoir défendre les choix.

Références : [communication entre processus Python 3.10](https://docs.python.org/3.10/library/multiprocessing.html#connection-objects),
[limites des hooks d'audit](https://docs.python.org/3.10/library/sys.html#sys.addaudithook),
[SDK MCP Python](https://github.com/modelcontextprotocol/python-sdk/tree/v1.x).
