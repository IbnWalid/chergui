# ADR-0010 : tableau de bord web en lecture seule, bibliothèque standard seule

**Statut** : accepté — 2026-12-09

## Contexte

La phase 3 demande un tableau de bord local : carte des drones, posture par
liaison, dernières alertes, indicateur de flotte. Contraintes posées : écoute sur
127.0.0.1 uniquement, aucune route qui écrit ou qui émet vers un drone, bibliothèque
de carte embarquée dans le dépôt (pas de CDN), CSP stricte, `X-Content-Type-Options`,
`frame-ancestors 'none'`, tests. FastAPI était proposé « ou un équivalent léger ».

Le besoin réel côté serveur est minuscule : trois fichiers statiques et **une** route
JSON en lecture (`GET /api/state`), consultée toutes les 2 s par un seul navigateur.

## Options étudiées

| Option | Dépendances ajoutées | Pour | Contre |
|---|---|---|---|
| FastAPI + Uvicorn | ~10 paquets (starlette, pydantic, pydantic-core compilé en Rust, anyio, h11, click…) | Validation, documentation OpenAPI, écosystème | Aucune de ces fonctions n'est utile ici ; une chaîne de dépendances bien plus large pour un capteur de sécurité |
| Starlette + Uvicorn | ~5 paquets | Plus léger que FastAPI | Même remarque, à moindre échelle |
| **`http.server` (bibliothèque standard)** | **aucune** | Rien à auditer en plus, maintenu avec CPython ; `ThreadingHTTPServer` suffit pour un client local | Pas de routage ni d'en-têtes automatiques : écrits à la main (≈ 150 lignes, testées) ; non prévu pour Internet (d'où la boucle locale imposée) |

Pour la carte : **Leaflet** (ou OpenLayers) n'a d'intérêt qu'avec des tuiles. Des
tuiles en ligne violeraient la CSP et, surtout, **révéleraient la zone de vol de la
flotte à un tiers** (chaque requête de tuile donne des coordonnées). Des tuiles hors
ligne pèseraient des centaines de Mo dans le dépôt. Retenu : une projection locale
dessinée en SVG par `app.js` (≈ 60 lignes), avec grille et barre d'échelle.

## Décision

- Serveur : `http.server.ThreadingHTTPServer` ; **aucune nouvelle dépendance**.
  `supply-chain-guard` (scan Python) passé quand même : deux alertes sur des fichiers
  `.pth` du Python système d'Ubuntu (`python3-setuptools`, `python3-zope.interface`),
  faux positifs vérifiés par `dpkg --verify` ; rien dans le venv du projet.
- Garanties, chacune testée : boucle locale seule (refus avant ouverture de la socket) ;
  `Host` vérifié contre le *DNS rebinding* (421 ; détail ci-dessous) ; GET et HEAD seuls (405 sinon) ;
  liste fermée de fichiers ; en-têtes de sécurité sur toutes les réponses, erreurs
  comprises ; en-tête `Server` sans version.
- Page : aucun script ni style en ligne (CSP `script-src 'self'` sans `unsafe-inline`),
  aucun `innerHTML` : les descriptions d'alertes contiennent des champs contrôlés par le
  trafic MAVLink et ne doivent jamais être interprétées comme du HTML.
- Un seul processus : la boucle du capteur tourne dans un fil d'exécution et alimente
  un état protégé par un verrou ; le serveur ne lit que des instantanés.
- Charte : la réponse HTTP au navigateur est la seule écriture réseau du paquet. Elle
  est déclarée comme **exception nommée** dans `tests/test_charte.py` (fichier
  `server.py`, cible `self.wfile`), et un test vérifie que `server.py` n'importe ni les
  sources ni pymavlink.

### Pourquoi l'usage reste strictement local

La documentation de Python le dit elle-même : `http.server` « n'est pas recommandé
pour la production » et n'implémente que des contrôles de sécurité de base
([docs.python.org, http.server](https://docs.python.org/3/library/http.server.html)).
Pas de TLS, pas d'authentification, pas de limite de débit ni de taille d'en-têtes
fine, un fil d'exécution par connexion. Ce n'est acceptable que parce que le serveur
n'est joignable que depuis la machine elle-même : la boucle locale est une **condition
de sécurité** de ce choix, pas une simple valeur par défaut. Elle est donc imposée par
le code (refus avant l'ouverture de la socket), pas par la documentation.

### En-tête `Host` (v0.5.1)

Le *DNS rebinding* contourne la boucle locale : une page tierce fait pointer son nom de
domaine vers 127.0.0.1, puis lit les réponses comme si elles venaient de son origine.
Le navigateur envoie alors `Host: nom-de-la-page-tierce:PORT`. Règle appliquée :

- exactement **un** en-tête `Host` ;
- valeur **exactement** égale à `127.0.0.1:PORT` ou `localhost:PORT` (PORT = port
  d'écoute réel) ; `[::1]:PORT` remplace `127.0.0.1:PORT` si l'écoute est en IPv6 ;
- sinon 421, avec les mêmes en-têtes de sécurité, et sans aucune donnée.

Comparaison exacte plutôt que normalisée : un navigateur légitime envoie toujours
`hôte:port` tel qu'il a été tapé ; refuser `localhost` sans port, `LOCALHOST:PORT`,
`localhost.:PORT` ou un autre port ne gêne personne et retire toute ambiguïté.
Conséquence pratique : un tunnel SSH doit garder **le même port** des deux côtés
(`ssh -L 8765:127.0.0.1:8765`) ; avec `-L 9000:…:8765`, le navigateur enverrait
`localhost:9000` et recevrait 421. Il suffit alors de lancer le tableau de bord avec
`--listen 127.0.0.1:9000`.

## Conséquences

- Pas d'authentification : un utilisateur local de la machine peut lire le tableau de
  bord (TM-012). Pour un accès à distance : tunnel SSH (`ssh -L 8765:127.0.0.1:8765`).
- Dans le labo, le tableau de bord tourne sur l'hôte, branché en client TCP du routeur
  (`tcp:127.0.0.1:5760`) : il voit la télémétrie, pas toutes les commandes (le routeur
  ne les recopie pas vers ce client). La capture complète reste celle du conteneur
  `capteur`, dont le réseau est celui du routeur et qui n'expose aucun port.
- Si le besoin grandit (plusieurs utilisateurs, authentification), cette ADR sera
  remplacée : proxy authentifiant devant, ou passage à Starlette.
