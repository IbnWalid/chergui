"""Enregistreur passif du labo : le trafic UDP des drones simulés, en ``.pcap``, sur stdout.

Même point d'écoute que le capteur (espace réseau du routeur, ports 14551 à 14554), même
règle : la socket ne sert qu'à recevoir. Lancé par ``benchmark/lab-session.sh``. Bibliothèque
standard seulement. Le nombre de paquets perdus par le noyau est écrit sur stderr.
"""

import signal
import socket
import struct
import sys
import time

ETH_P_ALL, ETH_P_IP, UDP = 0x0003, 0x0800, 17
PORTS = range(14551, 14555)
LINKTYPE_RAW = 101


def main() -> None:
    """Écrit chaque datagramme UDP du labo avec son heure, jusqu'à SIGTERM."""
    out = sys.stdout.buffer
    running = [True]
    signal.signal(signal.SIGTERM, lambda *_: running.clear())
    count = 0
    with socket.socket(socket.AF_PACKET, socket.SOCK_DGRAM, socket.htons(ETH_P_ALL)) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16 << 20)
        sock.settimeout(1)
        out.write(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, LINKTYPE_RAW))
        while running:
            try:
                packet, address = sock.recvfrom(65535)
            except TimeoutError:
                continue
            if address[1] != ETH_P_IP or len(packet) < 28 or packet[9] != UDP:
                continue
            header = (packet[0] & 0x0F) * 4
            if not {*struct.unpack_from("!HH", packet, header)} & {*PORTS}:
                continue
            seconds, micros = divmod(time.time_ns() // 1000, 1_000_000)
            out.write(struct.pack("<IIII", seconds, micros, len(packet), len(packet)) + packet)
            count += 1
        _received, lost = struct.unpack("II", sock.getsockopt(263, 6, 8))
        out.flush()
    print(f"{count} paquets enregistrés, {lost} perdus par le noyau", file=sys.stderr)


if __name__ == "__main__":
    main()
