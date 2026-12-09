"""Vérifie que le labo tourne : compte les HEARTBEAT reçus par identifiant de drone.

Se connecte en TCP au routeur MAVLink et lit le flux, sans jamais rien écrire
sur la socket (outil passif, comme le capteur). Bibliothèque standard
uniquement, pour pouvoir le lancer avant même ``uv sync``.

Usage : python3 lab/check_heartbeats.py [--host 127.0.0.1] [--port 5760]
        [--expect 3] [--timeout 30]
Code de sortie 0 si ``--expect`` drones distincts ont été vus, 1 sinon.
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


def main() -> int:
    """Écoute le routeur jusqu'à voir le nombre de drones attendu ou expiration."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5760)
    parser.add_argument("--expect", type=int, default=3, help="nombre de drones attendus")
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
        # Au moins 2 HEARTBEAT par drone : on est sûr que le flux est continu.
        if sum(1 for n in counts.values() if n >= 2) >= args.expect:
            break
    if sock is not None:
        sock.close()

    seen = ", ".join(f"sysid {s} : {n}" for s, n in sorted(counts.items())) or "aucun"
    print(f"HEARTBEAT reçus — {seen}")
    ok = sum(1 for n in counts.values() if n >= 2) >= args.expect
    print("Labo OK" if ok else f"Échec : {args.expect} drones attendus", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
