"""Fabrique tests/data/signed_replay.bin : flux signé enregistré, avec un rejeu à la fin.

Clé de signature factice (32 octets nuls) : le capteur ne vérifie pas la
signature, seul l'horodatage compte. Contenu :
- 40 HEARTBEAT de sysid 1/compid 1, link_id 0, horodatages croissants ;
- puis les trames 10 à 14 recopiées telles quelles (horodatages anciens) : le rejeu.

Le fichier se lit comme n'importe quel enregistrement (``file:``) ; il ne sert
qu'aux tests unitaires et n'est jamais réémis sur un réseau.
Usage : uv run python tests/data/make_signed_replay.py
"""

from pathlib import Path

from pymavlink.dialects.v20 import ardupilotmega as mavlink

START = 400_000_000_000  # ≈ 2016-04 en unités de 10 µs : valeur quelconque


def build() -> bytes:
    """Renvoie les octets du flux enregistré."""
    packer = mavlink.MAVLink(None, srcSystem=1, srcComponent=1)
    packer.signing.secret_key = bytes(32)
    packer.signing.sign_outgoing = True
    packer.signing.link_id = 0
    frames = []
    for i in range(40):
        packer.signing.timestamp = START + i * 100_000  # une trame par seconde
        message = mavlink.MAVLink_heartbeat_message(2, 3, 0, 0, 4, 3)
        frames.append(message.pack(packer))
    return b"".join(frames + frames[10:15])


if __name__ == "__main__":
    target = Path(__file__).with_name("signed_replay.bin")
    target.write_bytes(build())
    print(f"{target} : {target.stat().st_size} octets")
