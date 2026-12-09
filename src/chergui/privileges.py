"""Abandon des privilèges après l'ouverture de la source (voir ADR-0005, TM-009).

La capture réseau exige ``CAP_NET_RAW`` au moment où la socket est **créée** ;
ensuite, la socket reste utilisable sans aucun privilège. Le capteur peut donc
démarrer en root (avec cette seule capacité), ouvrir sa socket, puis devenir
un utilisateur ordinaire pour tout le reste de sa vie, c'est-à-dire pendant
qu'il analyse du trafic potentiellement hostile.

Pourquoi pas une capacité de fichier (``setcap cap_net_raw+ep``) sur
l'interpréteur avec un utilisateur non root : le noyau ignore les capacités de
fichier quand ``no_new_privs`` est actif (``no-new-privileges`` de Docker), et
il faudrait renoncer à cette protection. Ici on garde les deux.
"""

import os
from pathlib import Path


class PrivilegeError(RuntimeError):
    """Impossible d'abandonner les privilèges comme demandé : le capteur s'arrête."""


def parse_user(text: str) -> tuple[int, int]:
    """Analyse « UID:GID » (entiers, différents de 0) ; lève ValueError sinon."""
    uid_text, sep, gid_text = text.partition(":")
    if not sep or not uid_text.isdigit() or not gid_text.isdigit():
        raise ValueError(f"« {text} » : UID:GID numériques attendus (ex. 1001:1001)")
    uid, gid = int(uid_text), int(gid_text)
    if uid == 0 or gid == 0:
        raise ValueError(f"« {text} » : abandonner les privilèges pour root n'a pas de sens")
    return uid, gid


def drop_privileges(uid: int, gid: int) -> None:
    """Devient ``uid:gid`` sans groupes ni capacités, puis vérifie qu'il n'y a pas de retour.

    Sans privilège au départ, seul le cas « déjà ``uid:gid`` » est accepté.
    Lève ``PrivilegeError`` si un contrôle échoue : mieux vaut s'arrêter que de
    tourner avec des privilèges qu'on croyait abandonnés.
    """
    if os.geteuid() != 0:
        if (os.getuid(), os.getgid()) == (uid, gid):
            return
        raise PrivilegeError(
            f"impossible de devenir {uid}:{gid} : le processus n'est pas root "
            f"(uid {os.getuid()}, gid {os.getgid()})"
        )
    try:
        os.setgroups([])
        os.setgid(gid)  # le groupe d'abord : après setuid, on n'en aurait plus le droit
        os.setuid(uid)  # de root vers non-root : le noyau efface toutes les capacités
    except OSError as error:
        # Ex. conteneur sans CAP_SETUID / CAP_SETGID : root, mais sans droit d'en sortir.
        raise PrivilegeError(f"changement d'identité refusé par le noyau ({error})") from error
    try:
        os.setuid(0)
    except PermissionError:
        pass
    else:
        raise PrivilegeError("retour à root encore possible après l'abandon des privilèges")
    effective = effective_capabilities()
    if effective:
        raise PrivilegeError(f"capacités encore actives après l'abandon : {effective:#x}")


def effective_capabilities(status: Path = Path("/proc/self/status")) -> int:
    """Renvoie le masque des capacités effectives (``CapEff``), 0 hors Linux."""
    try:
        for line in status.read_text().splitlines():
            if line.startswith("CapEff:"):
                return int(line.split()[1], 16)
    except OSError:
        pass
    return 0
