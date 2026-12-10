"""Vérifie que le labo tourne : compte les HEARTBEAT reçus par identifiant de drone.

Se connecte en TCP au routeur MAVLink et lit le flux, sans jamais rien écrire
sur la socket (outil passif, comme le capteur). Bibliothèque standard
uniquement, pour pouvoir le lancer avant même ``uv sync``.

Usage : python3 lab/check_heartbeats.py [--host 127.0.0.1] [--port 5760]
        [--sysids 1,2,3] [--timeout 30]
Code de sortie 0 si **chacun** des sysid attendus a envoyé au moins deux
HEARTBEAT, 1 sinon. On vérifie des identifiants précis, pas un nombre : un
relevé « sysid 1, 3, 255 » (deux drones et une station sol) compte bien trois
émetteurs, mais le drone 2 manque (v0.5.2).
"""

import argparse
import socket
import sys
import time

MAGIC_V1 = 0xFE
MAGIC_V2 = 0xFD
HEARTBEAT_ID = 0
SIGNED_FLAG = 0x01
SIGNATURE_LEN = 13


def extract_frames(buffer: bytearray) -> list[tuple[int, int]]:
    """Extrait les trames complètes du tampon et renvoie (sysid, msgid) pour chacune.

    Les octets consommés sont retirés du tampon ; une trame incomplète reste
    en attente de la suite. Les octets qui ne commencent pas une trame sont
    ignorés (resynchronisation sur le prochain octet magique).
    """
    frames = []
    while buffer:
        magic = buffer[0]
        if magic == MAGIC_V2:
            if len(buffer) < 10:
                break
            length, incompat = buffer[1], buffer[2]
            total = 10 + length + 2 + (SIGNATURE_LEN if incompat & SIGNED_FLAG else 0)
            if len(buffer) < total:
                break
            sysid = buffer[5]
            msgid = int.from_bytes(buffer[7:10], "little")
        elif magic == MAGIC_V1:
            if len(buffer) < 6:
                break
            total = 6 + buffer[1] + 2
            if len(buffer) < total:
                break
            sysid, msgid = buffer[3], buffer[5]
        else:
            del buffer[0]
            continue
        frames.append((sysid, msgid))
        del buffer[:total]
    return frames


MIN_HEARTBEATS = 2  # au moins deux : le flux est continu, pas un message isolé


def parse_sysids(text: str) -> list[int]:
    """Lit « 1,2,3 » ; refuse une liste vide ou un identifiant hors de 1..255."""
    try:
        sysids = sorted({int(part) for part in text.split(",") if part.strip()})
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"liste de sysid attendue, pas {text!r}") from error
    if not sysids or not all(1 <= s <= 255 for s in sysids):
        raise argparse.ArgumentTypeError(f"sysid entre 1 et 255 attendus, pas {text!r}")
    return sysids


def missing_sysids(counts: dict[int, int], expected: list[int]) -> list[int]:
    """Sysid attendus qui n'ont pas encore envoyé ``MIN_HEARTBEATS`` HEARTBEAT."""
    return [s for s in expected if counts.get(s, 0) < MIN_HEARTBEATS]


def main() -> int:
    """Écoute le routeur jusqu'à voir le nombre de drones attendu ou expiration."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5760)
    parser.add_argument(
        "--sysids", type=parse_sysids, default=[1, 2, 3], help="sysid attendus, ex. 1,2,3"
    )
    parser.add_argument("--timeout", type=float, default=30.0, help="délai maximal en secondes")
    args = parser.parse_args()

    deadline = time.monotonic() + args.timeout
    counts: dict[int, int] = {}
    buffer = bytearray()
    sock = None
    while time.monotonic() < deadline:
        try:
            if sock is None:
                sock = socket.create_connection((args.host, args.port), timeout=2)
            data = sock.recv(4096)
            if not data:
                raise ConnectionError("connexion fermée par le routeur")
        except OSError:
            # Routeur pas encore prêt : on réessaie jusqu'à l'échéance.
            if sock is not None:
                sock.close()
                sock = None
            buffer.clear()
            time.sleep(1)
            continue
        buffer.extend(data)
        for sysid, msgid in extract_frames(buffer):
            if msgid == HEARTBEAT_ID:
                counts[sysid] = counts.get(sysid, 0) + 1
        if not missing_sysids(counts, args.sysids):
            break
    if sock is not None:
        sock.close()

    seen = ", ".join(f"sysid {s} : {n}" for s, n in sorted(counts.items())) or "aucun"
    print(f"HEARTBEAT reçus — {seen}")
    missing = missing_sysids(counts, args.sysids)
    if missing:
        absent = ", ".join(str(s) for s in missing)
        print(f"Échec : pas de flux continu pour le(s) sysid {absent}", file=sys.stderr)
        return 1
    print("Labo OK : sysid " + ", ".join(str(s) for s in args.sysids))
    return 0


if __name__ == "__main__":
    sys.exit(main())
