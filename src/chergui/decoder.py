"""Décodage des trames MAVLink et conversion en enregistrements JSON.

Le décodeur s'appuie sur l'analyseur de pymavlink (dialecte ``ardupilotmega``,
qui inclut ``common`` : il couvre ArduPilot et l'essentiel de PX4). L'objet
pymavlink est créé **sans fichier de sortie** : même par erreur, il ne pourrait
rien émettre.
"""

from datetime import datetime

from pymavlink.dialects.v20 import ardupilotmega as mavlink

# Bit 0 des « incompat_flags » de l'en-tête MAVLink2 : la trame porte un bloc de signature.
SIGNED_FLAG = mavlink.MAVLINK_IFLAG_SIGNED


class FrameDecoder:
    """Découpe un flux d'octets en messages MAVLink, en tolérant les octets parasites."""

    def __init__(self) -> None:
        """Prépare un analyseur pymavlink passif (sans sortie) et ses compteurs."""
        self._parser = mavlink.MAVLink(file=None)
        # Mode robuste : un octet invalide est sauté au lieu de lever une exception.
        self._parser.robust_parsing = True
        self.bad_frames = 0

    def feed(self, data: bytes) -> list[mavlink.MAVLink_message]:
        """Ajoute des octets reçus et renvoie les messages complets décodés.

        Les fragments invalides (CRC faux, octets hors trame) ne sont pas
        renvoyés : ils sont seulement comptés dans ``bad_frames``.
        """
        messages = self._parser.parse_buffer(data) or []
        valid = []
        for message in messages:
            if message.get_type() == "BAD_DATA":
                self.bad_frames += 1
            else:
                valid.append(message)
        return valid


def is_signed(message: mavlink.MAVLink_message) -> bool:
    """Indique si la trame porte un bloc de signature MAVLink2.

    On lit le drapeau de l'en-tête et non ``message.get_signed()`` : sans clé,
    pymavlink ne vérifie pas la signature et répond toujours ``False``. La
    valeur signifie donc « signature présente », pas « signature valide ».
    """
    return bool(message.get_header().incompat_flags & SIGNED_FLAG)


def to_record(message: mavlink.MAVLink_message, received_at: datetime) -> dict:
    """Convertit un message décodé en enregistrement prêt à sérialiser en JSON.

    Champs : ``timestamp`` (réception, ISO 8601 UTC à la milliseconde),
    ``sysid``, ``compid``, ``type`` (nom MAVLink, ex. ``HEARTBEAT``) et
    ``signed`` (voir :func:`is_signed`).
    """
    return {
        "timestamp": received_at.isoformat(timespec="milliseconds"),
        "sysid": message.get_srcSystem(),
        "compid": message.get_srcComponent(),
        "type": message.get_type(),
        "signed": is_signed(message),
    }
