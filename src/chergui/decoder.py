"""Décodage des trames MAVLink et conversion en enregistrements JSON.

Découpage des trames fait ici, décodage confié à pymavlink
-----------------------------------------------------------
L'analyseur incrémental de pymavlink a un défaut gênant pour un capteur de
sécurité : un seul octet parasite égal à un marqueur de début (0xFE ou 0xFD)
lui fait lire une fausse longueur et avaler jusqu'à ~280 octets de trafic réel,
sans retour en arrière après l'échec du CRC. Le capteur serait aveuglé à bas coût.

Le capteur découpe donc lui-même les trames candidates et demande à pymavlink
de décoder et vérifier chacune (``MAVLink.decode``). En cas d'échec, il avance
d'**un seul octet** et cherche le marqueur suivant : les vraies trames cachées
derrière une fausse amorce sont retrouvées.

Principe général : des octets **invérifiables** (bloc de signature, que le CRC ne
couvre pas et que le capteur ne peut pas contrôler sans clé ; message
d'identifiant inconnu, dont le CRC est incalculable) ne doivent jamais avaler des
octets **vérifiables** (une trame connue au CRC correct). Tests de propriétés :
tests/test_decoder_properties.py.

L'objet pymavlink est créé **sans fichier de sortie** : même par erreur, il ne
pourrait rien émettre. Dialecte ``ardupilotmega`` (inclut ``common``).
"""

import re
from datetime import datetime

from pymavlink.dialects.v20 import ardupilotmega as mavlink

MAGIC_V1 = mavlink.PROTOCOL_MARKER_V1  # 0xFE
MAGIC_V2 = mavlink.PROTOCOL_MARKER_V2  # 0xFD
MAGICS = (MAGIC_V1, MAGIC_V2)
# Un seul parcours pour trouver l'un ou l'autre marqueur (deux « find » successifs
# reparcourraient la fin du tampon à chaque octet parasite).
MAGIC_PATTERN = re.compile(rb"[\xfd\xfe]")
HEADER_V1 = 6
HEADER_V2 = 10
CRC_LEN = 2
SIGNATURE_LEN = mavlink.MAVLINK_SIGNATURE_BLOCK_LEN  # 13
# Bit 0 des « incompat_flags » de l'en-tête MAVLink2 : la trame porte un bloc de signature.
SIGNED_FLAG = mavlink.MAVLINK_IFLAG_SIGNED
# Nombre maximal de messages inconnus consécutifs validés l'un par l'autre.
MAX_UNKNOWN_CHAIN = 8


class FrameDecoder:
    """Découpe un flux d'octets en messages MAVLink, avec resynchronisation octet par octet."""

    def __init__(self, datagrams: bool = False) -> None:
        """Prépare un analyseur pymavlink passif (sans sortie), un tampon et un compteur.

        ``datagrams`` : chaque appel à :meth:`feed` apporte un datagramme entier. Une
        trame qui finit exactement avec lui est complète : rien à attendre pour lever
        un doute sur sa signature ou sur un message hors dialecte (v0.6.1).
        """
        self._datagrams = datagrams
        self._parser = mavlink.MAVLink(file=None)
        self._buffer = bytearray()
        # Vrai pendant flush() : plus aucun octet n'arrivera, rien ne peut être attendu.
        self._final = False
        # Nombre de fausses amorces ou trames corrompues écartées.
        self.bad_frames = 0

    @property
    def pending(self) -> bool:
        """Indique si des octets attendent la suite d'une trame."""
        return bool(self._buffer)

    def feed(self, data: bytes) -> list[mavlink.MAVLink_message]:
        """Ajoute des octets reçus et renvoie les messages complets et valides.

        Une trame incomplète reste dans le tampon jusqu'au prochain appel.
        Les octets hors trame sont ignorés ; chaque candidat invalide (CRC faux,
        en-tête impossible) est compté dans ``bad_frames``.
        """
        self._buffer.extend(data)
        return self._extract(final=False)

    def flush(self) -> list[mavlink.MAVLink_message]:
        """Termine le flux : décode ce qui reste, sans plus attendre d'octets.

        À appeler quand la source est finie (fin de fichier, connexion fermée).
        Une fausse amorce qui annonçait une longueur dépassant la fin du flux
        est alors écartée, et les vraies trames qu'elle recouvrait sont retrouvées.
        """
        return self._extract(final=True)

    def _extract(self, final: bool) -> list[mavlink.MAVLink_message]:
        """Extrait les messages du tampon ; en mode ``final``, rien n'est mis en attente."""
        self._final = final
        messages = []
        pos = 0  # index de lecture : on ne recopie le tampon qu'une fois, à la fin
        while True:
            pos = self._next_magic(pos)
            if pos < 0:
                pos = len(self._buffer)
                break
            status, message, size = self._try_frame(pos)
            if status == "wait" and final:
                status = "bad"
            if status == "wait":
                break
            if status == "ok":
                messages.append(message)
                pos += size
            else:
                self.bad_frames += 1
                pos += 1  # resynchronisation : on avance d'un seul octet
        del self._buffer[:pos]
        return messages

    def _next_magic(self, pos: int) -> int:
        """Renvoie la position du prochain marqueur de début à partir de ``pos``, ou -1."""
        match = MAGIC_PATTERN.search(self._buffer, pos)
        return match.start() if match else -1

    def _frame_size(self, pos: int) -> int | None:
        """Calcule la taille de la trame candidate qui commence à ``pos``.

        Renvoie ``None`` si l'en-tête n'est pas encore complet, ``0`` si
        l'en-tête est impossible (drapeaux d'incompatibilité inconnus).
        """
        buffer = self._buffer
        available = len(buffer) - pos
        if buffer[pos] == MAGIC_V1:
            if available < HEADER_V1:
                return None
            return HEADER_V1 + buffer[pos + 1] + CRC_LEN
        if available < HEADER_V2:
            return None
        incompat = buffer[pos + 2]
        if incompat & ~SIGNED_FLAG:
            return 0
        signature = SIGNATURE_LEN if incompat & SIGNED_FLAG else 0
        return HEADER_V2 + buffer[pos + 1] + CRC_LEN + signature

    def _try_frame(
        self, pos: int, depth: int = 0
    ) -> tuple[str, mavlink.MAVLink_message | None, int]:
        """Essaie de décoder la trame qui commence à ``pos`` dans le tampon.

        Renvoie ``("ok", message, taille)``, ``("wait", None, 0)`` s'il manque
        des octets, ou ``("bad", None, 0)`` si la trame est invalide.
        """
        size = self._frame_size(pos)
        end = pos + (size or 0)
        if size is None or len(self._buffer) < end:
            return "wait", None, 0
        if size == 0:
            return "bad", None, 0
        try:
            message = self._parser.decode(self._buffer[pos:end])
        except mavlink.MAVError:
            return "bad", None, 0
        if has_signature(message) and not isinstance(message, mavlink.MAVLink_unknown):
            # Le CRC ne couvre pas le bloc de signature, et sans clé on ne peut pas
            # le vérifier. Si une trame valide commence dans ces 13 octets, c'est
            # que la signature manquait : on garde la trame (son CRC est bon) mais
            # on ne consomme pas la suite, sinon la trame suivante serait avalée.
            signature_start = end - SIGNATURE_LEN
            hidden = self._known_frame_inside(signature_start, end, self._closes_datagram(end))
            if hidden == "wait":
                return "wait", None, 0
            if hidden == "found":
                return "ok", message, signature_start - pos
        if isinstance(message, mavlink.MAVLink_unknown):
            # Identifiant hors dialecte : pymavlink ne peut pas vérifier son CRC.
            # On ne l'accepte que si la trame suivante est elle-même valide (CRC
            # vérifié, ou inconnue validée de la même façon, profondeur bornée).
            # Sinon, une fausse amorce suivie d'octets quelconques avalerait le flux.
            if depth >= MAX_UNKNOWN_CHAIN:
                return "bad", None, 0
            if self._closes_datagram(end):
                # Longueur annoncée = fin du datagramme : trame entière, sauf si elle
                # recouvre une trame vérifiable.
                if self._known_frame_inside(pos + 1, end, closed=True) != "none":
                    return "bad", None, 0
                message._header = _read_header(self._buffer, pos)
                return "ok", message, size
            if len(self._buffer) == end:
                return "wait", None, 0
            if self._buffer[end] not in MAGICS:
                return "bad", None, 0
            hidden = self._known_frame_inside(pos + 1, end)
            if hidden != "none":
                return ("wait" if hidden == "wait" else "bad"), None, 0
            next_status, _next, _size = self._try_frame(end, depth + 1)
            if next_status != "ok":
                return next_status, None, 0
            # pymavlink ne remplit pas l'en-tête des messages inconnus : on le lit
            # dans les octets, sinon sysid et compid vaudraient 0.
            message._header = _read_header(self._buffer, pos)
        return "ok", message, size

    def _closes_datagram(self, end: int) -> bool:
        """Indique si la trame qui finit à ``end`` finit aussi le datagramme reçu."""
        return self._datagrams and not self._final and len(self._buffer) == end

    def _known_frame_inside(self, start: int, end: int, closed: bool = False) -> str:
        """Cherche une trame connue et valide qui commencerait entre ``start`` et ``end``.

        Si une telle trame existe, le candidat inconnu qui la recouvre est une
        fausse amorce. Renvoie ``"found"``, ``"wait"`` (trame intérieure encore
        incomplète) ou ``"none"``. ``closed`` : plus aucun octet n'est attendu.
        """
        pos = self._next_magic(start)
        while 0 <= pos < end:
            size = self._frame_size(pos)
            if size is None or len(self._buffer) < pos + (size or 0):
                if not (self._final or closed):
                    return "wait"
                # Rien ne suivra : une trame intérieure incomplète ne sera jamais valide.
                pos = self._next_magic(pos + 1)
                continue
            if size:
                try:
                    inner = self._parser.decode(self._buffer[pos : pos + size])
                except mavlink.MAVError:
                    inner = None
                if inner is not None and not isinstance(inner, mavlink.MAVLink_unknown):
                    return "found"
            pos = self._next_magic(pos + 1)
        return "none"


def _read_header(buffer: bytearray, pos: int) -> mavlink.MAVLink_header:
    """Lit l'en-tête MAVLink (v1 ou v2) de la trame qui commence à ``pos``."""
    if buffer[pos] == MAGIC_V1:
        length, seq, sysid, compid, msgid = buffer[pos + 1 : pos + 6]
        return mavlink.MAVLink_header(msgid, 0, 0, length, seq, sysid, compid)
    length, incompat, compat, seq, sysid, compid = buffer[pos + 1 : pos + 7]
    msgid = int.from_bytes(buffer[pos + 7 : pos + 10], "little")
    return mavlink.MAVLink_header(msgid, incompat, compat, length, seq, sysid, compid)


def has_signature(message: mavlink.MAVLink_message) -> bool:
    """Indique si la trame porte un bloc de signature MAVLink2.

    On lit le drapeau de l'en-tête et non ``message.get_signed()`` : sans clé,
    pymavlink ne vérifie pas la signature et répond toujours ``False``. La
    valeur signifie donc « signature présente », pas « signature valide ».
    """
    return bool(message.get_header().incompat_flags & SIGNED_FLAG)


HEADER_LEN_V2 = 10
CRC_LEN = 2
SIGNATURE_LEN = 13


def signature_info(message: mavlink.MAVLink_message) -> tuple[int, int] | None:
    """Renvoie ``(link_id, horodatage)`` du bloc de signature, ou ``None`` s'il manque.

    Bloc MAVLink2 de 13 octets : ``link_id`` (1), horodatage (6, petit-boutiste,
    unités de 10 µs depuis le 1er janvier 2015), signature (6). La signature
    elle-même n'est pas vérifiable sans la clé ; l'horodatage, si : il doit
    croître pour chaque flux (sysid, compid, link_id). Une trame dont le bloc est
    absent ou tronqué renvoie ``None``.
    """
    if not has_signature(message):
        return None
    buffer = message.get_msgbuf()
    if len(buffer) != HEADER_LEN_V2 + message.get_header().mlen + CRC_LEN + SIGNATURE_LEN:
        return None
    block = buffer[-SIGNATURE_LEN:]
    return block[0], int.from_bytes(block[1:7], "little")


def mavlink_version(message: mavlink.MAVLink_message) -> int:
    """Renvoie 1 ou 2 selon le marqueur de début de la trame reçue.

    Une trame MAVLink 1 ne peut pas être signée : la signature n'existe qu'en v2.
    """
    return 1 if message.get_msgbuf()[0] == MAGIC_V1 else 2


def to_record(message: mavlink.MAVLink_message, received_at: datetime) -> dict:
    """Convertit un message décodé en enregistrement prêt à sérialiser en JSON.

    Champs : ``timestamp`` (réception, ISO 8601 UTC à la milliseconde),
    ``sysid``, ``compid``, ``type`` (nom MAVLink, ex. ``HEARTBEAT``) et
    ``signature_present`` (voir :func:`has_signature`).
    """
    return {
        "timestamp": received_at.isoformat(timespec="milliseconds"),
        "sysid": message.get_srcSystem(),
        "compid": message.get_srcComponent(),
        "type": message.get_type(),
        "signature_present": has_signature(message),
    }
