"""Fixtures partagées : fabrication de trames MAVLink en mémoire et horloge figée.

Les trames sont construites uniquement en mémoire (``pack``), pour servir de
données d'entrée au décodeur. Rien n'est envoyé à un drone.
"""

import os
from datetime import UTC, datetime

import pytest
from hypothesis import settings
from pymavlink.dialects.v20 import ardupilotmega as mavlink

# Profils hypothesis : « default » pour chaque exécution, « intense » pour une campagne longue
# (HYPOTHESIS_PROFILE=intense uv run pytest tests/test_decoder_properties.py).
settings.register_profile("default", max_examples=200)
settings.register_profile("intense", max_examples=5000)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))

FIXED_TIME = datetime(2026, 1, 2, 3, 4, 5, 678000, tzinfo=UTC)


def make_heartbeat(
    sysid: int = 1, compid: int = 1, *, signed: bool = False, seq: int = 0, custom_mode: int = 0
) -> bytes:
    """Renvoie les octets d'une trame HEARTBEAT MAVLink2, signée ou non (``seq`` au choix)."""
    packer = mavlink.MAVLink(None, srcSystem=sysid, srcComponent=compid)
    packer.seq = seq
    if signed:
        # Clé de test factice (32 octets nuls) : sert seulement à produire un bloc de signature.
        packer.signing.secret_key = bytes(32)
        packer.signing.sign_outgoing = True
        packer.signing.timestamp = 1
    message = mavlink.MAVLink_heartbeat_message(
        type=mavlink.MAV_TYPE_QUADROTOR,
        autopilot=mavlink.MAV_AUTOPILOT_ARDUPILOTMEGA,
        base_mode=0,
        custom_mode=custom_mode,
        system_status=mavlink.MAV_STATE_STANDBY,
        mavlink_version=3,
    )
    return message.pack(packer)


def make_heartbeat_v1(sysid: int = 1, compid: int = 1) -> bytes:
    """Renvoie les octets d'une trame HEARTBEAT MAVLink1 (jamais signée)."""
    packer = mavlink.MAVLink(None, srcSystem=sysid, srcComponent=compid)
    packer.WIRE_PROTOCOL_VERSION = "1.0"
    message = mavlink.MAVLink_heartbeat_message(2, 3, 0, 0, 3, 3)
    return message.pack(packer, force_mavlink1=True)


@pytest.fixture
def fixed_clock():
    """Horloge de test qui renvoie toujours le même instant."""
    return lambda: FIXED_TIME


def pack(message, sysid: int = 1, compid: int = 1, *, seq: int = 0, signed: bool = False) -> bytes:
    """Encode un message pymavlink quelconque en trame MAVLink2 (en mémoire)."""
    packer = mavlink.MAVLink(None, srcSystem=sysid, srcComponent=compid)
    packer.seq = seq
    if signed:
        packer.signing.secret_key = bytes(32)  # clé factice
        packer.signing.sign_outgoing = True
        packer.signing.timestamp = 1
    return message.pack(packer)


def decoded(message, sysid: int = 1, compid: int = 1, *, seq: int = 0, signed: bool = False):
    """Encode puis décode un message : renvoie l'objet tel que le capteur le voit."""
    from chergui.decoder import FrameDecoder

    (result,) = FrameDecoder().feed(pack(message, sysid, compid, seq=seq, signed=signed))
    return result


def heartbeat_message():
    """Message HEARTBEAT d'un quadricoptère ArduPilot."""
    return mavlink.MAVLink_heartbeat_message(2, 3, 0, 0, 4, 3)
