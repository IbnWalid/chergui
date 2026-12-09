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
  `Host` vérifié contre le *DNS rebinding* (421) ; GET et HEAD seuls (405 sinon) ;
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

## Conséquences

- Pas d'authentification : un utilisateur local de la machine peut lire le tableau de
  bord (TM-012). Pour un accès à distance : tunnel SSH (`ssh -L 8765:127.0.0.1:8765`).
- Dans le labo, le tableau de bord tourne sur l'hôte, branché en client TCP du routeur
  (`tcp:127.0.0.1:5760`) : il voit la télémétrie, pas toutes les commandes (le routeur
  ne les recopie pas vers ce client). La capture complète reste celle du conteneur
  `capteur`, dont le réseau est celui du routeur et qui n'expose aucun port.
- Si le besoin grandit (plusieurs utilisateurs, authentification), cette ADR sera
  remplacée : proxy authentifiant devant, ou passage à Starlette.
