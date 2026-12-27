"""Convertit des jeux de données publics en captures lues par Chergui (``.tlog``, ADR-0014).

Deux jeux sont convertibles (docs/datasets.md) :

- ``mavhoney`` : MAVHoney-D46, CSV d'un pot de miel. Le CSV donne le type et la charge
  utile de chaque message, pas l'en-tête : le sysid, le compid et le numéro de séquence
  sont **reconstruits** (constantes ci-dessous), la signature n'est pas connue ;
- ``odid`` : captures Wi-Fi et Bluetooth de Remote ID (Open Drone ID, ASTM F3411). Les
  positions diffusées deviennent des ``OPEN_DRONE_ID_LOCATION``, comme le ferait un
  récepteur relié au bus MAVLink. Le sysid est choisi, faute de correspondance.

Fichiers seulement : rien n'est envoyé. Usage ::

    uv run python benchmark/convert.py mavhoney adaptive_data.csv sortie.tlog
    uv run python benchmark/convert.py odid capture.pcap sortie.tlog
"""

import argparse
import csv
import struct
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import yaml
from pymavlink.dialects.v20 import ardupilotmega as mavlink
from pymavlink.generator.mavcrc import x25crc

# En-tête absent du jeu MAVHoney : identité habituelle d'une station sol. Conséquence :
# CHG-001, CHG-002 et CHG-006 ne sont pas évaluables sur ce jeu.
ASSUMED_SYSID, ASSUMED_COMPID = 255, 190
# Jeu Remote ID : drone et module arbitraires.
ODID_SYSID, ODID_COMPID = 1, 236
LOCATION, PACK = 0x1, 0xF
ODID_SIZE = 25  # octets d'un message Open Drone ID
# Ce qui précède le compteur puis le message : OUI ASTM + type 0x0D (balise Wi-Fi),
# identifiant de service NAN « org.opendroneid.remoteid », UUID 0xFFFA + code 0x0D (Bluetooth).
MARKERS = (b"\xfa\x0b\xbc\x0d", b"\x88\x69\x19\x9d\x92\x09", b"\xfa\xff\x0d")
MAX_PACKET = 1 << 18
NORDIC_BLE = 272  # type de lien du sniffer Bluetooth nRF : bit 0 de l'octet 8 = CRC valide


class ConversionError(ValueError):
    """Fichier source inexploitable."""


@dataclass(frozen=True)
class Entry:
    """Trame horodatée ; ``label`` : étiquette du jeu d'origine, s'il en donne une."""

    at_us: int  # µs depuis 1970, UTC
    frame: bytes
    label: str = ""
    name: str = ""


def to_us(moment: datetime) -> int:
    """Convertit une date en µs entières (sans arrondi flottant)."""
    delta = moment - datetime(1970, 1, 1, tzinfo=UTC)
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds


def frame_from_payload(msg_id: int, payload: bytes, seq: int, sysid: int, compid: int) -> bytes:
    """Recompose une trame MAVLink2 non signée autour d'une charge utile enregistrée."""
    if msg_id not in mavlink.mavlink_map:
        raise ConversionError(f"message {msg_id} absent du dialecte")
    head = struct.pack("<BBBBBB", len(payload), 0, 0, seq % 256, sysid, compid)
    body = head + msg_id.to_bytes(3, "little") + payload
    crc = x25crc(body)
    crc.accumulate(bytes([mavlink.mavlink_map[msg_id].crc_extra]))
    return b"\xfd" + body + struct.pack("<H", crc.crc)


def read_mavhoney(path: Path) -> Iterator[Entry]:
    """Lit ``adaptive_data.csv`` ; ignore les sondes qui ne sont pas du MAVLink valide.

    Heures sans fuseau dans le CSV : considérées UTC (sans effet sur les écarts).
    """
    seq = 0
    with path.open(encoding="utf-8", errors="replace", newline="") as handle:
        for row in csv.DictReader(handle):
            try:
                msg_id, payload = int(row["msg_id"]), bytes.fromhex(row["payload_hex"])
                moment = datetime.fromisoformat(row["timestamp"]).replace(tzinfo=UTC)
                expected = mavlink.mavlink_map[msg_id]
            except (KeyError, TypeError, ValueError):
                continue
            # Charge utile plus longue que le message : trame malformée, non rejouable.
            if not payload or len(payload) > expected.unpacker.size:
                continue
            frame = frame_from_payload(msg_id, payload, seq, ASSUMED_SYSID, ASSUMED_COMPID)
            seq += 1
            yield Entry(to_us(moment), frame, row.get("intent") or "", expected.msgname)


def read_packets(data: bytes) -> Iterator[tuple[int, bytes]]:
    """Paquets (µs, octets) d'un ``.pcap`` ou d'un ``.pcapng`` petit-boutiste.

    Les trames Bluetooth au CRC faux sont écartées : un récepteur les jetterait.
    """
    if data[:4] in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1"):
        divisor = 1 if data[0] == 0xD4 else 1000
        at = 24
        while at + 16 <= len(data):
            seconds, fraction, size, _ = struct.unpack_from("<IIII", data, at)
            packet = data[at + 16 : at + 16 + size]
            if size > MAX_PACKET or len(packet) < size:
                return
            yield seconds * 1_000_000 + fraction // divisor, packet
            at += 16 + size
        return
    if data[:4] != b"\x0a\x0d\x0d\x0a" or data[8:12] != b"\x4d\x3c\x2b\x1a":
        raise ConversionError("ni .pcap ni .pcapng petit-boutiste")
    interfaces: list[tuple[int, int]] = []  # (type de lien, unités par seconde)
    at = 0
    while at + 12 <= len(data):
        kind, size = struct.unpack_from("<II", data, at)
        if size < 12 or size % 4 or at + size > len(data):
            return
        block = data[at + 8 : at + size - 4]
        if kind == 1:
            link = struct.unpack_from("<H", block)[0] if len(block) >= 8 else 0
            interfaces.append((link, _resolution(block[8:])))
        elif kind == 6 and len(block) >= 20:
            interface, high, low, captured = struct.unpack_from("<IIII", block)
            if interface < len(interfaces) and captured <= len(block) - 20:
                link, unit = interfaces[interface]
                packet = block[20 : 20 + captured]
                if link != NORDIC_BLE or (len(packet) > 8 and packet[8] & 1):
                    yield ((high << 32) | low) * 1_000_000 // unit, packet
        at += size


def _resolution(options: bytes) -> int:
    """Option ``if_tsresol`` (9) d'une interface pcapng ; µs par défaut."""
    at = 0
    while at + 4 <= len(options):
        code, size = struct.unpack_from("<HH", options, at)
        if code == 9 and size == 1 and at + 4 < len(options):
            value = options[at + 4]
            return 2 ** (value & 0x7F) if value & 0x80 else 10**value
        if code == 0:
            break
        at += 4 + size + (-size % 4)
    return 1_000_000


def odid_locations(packet: bytes) -> list[bytes]:
    """Messages « Location » (25 octets) d'un paquet radio, seuls ou dans un paquet groupé."""
    for marker in MARKERS:
        found = packet.find(marker)
        if found < 0:
            continue
        start = found + len(marker)
        # Un compteur d'un octet précède le message ; le NAN y ajoute son propre en-tête.
        for at in range(start, min(start + 12, len(packet))):
            kind = packet[at] >> 4
            if kind == PACK and packet[at + 1 : at + 2] == bytes([ODID_SIZE]):
                count = packet[at + 2] if at + 2 < len(packet) else 0
                body = packet[at + 3 : at + 3 + count * ODID_SIZE]
                if 1 <= count <= 9 and len(body) == count * ODID_SIZE:
                    parts = [body[i : i + ODID_SIZE] for i in range(0, len(body), ODID_SIZE)]
                    return [part for part in parts if part[0] >> 4 == LOCATION]
        # Message seul (Bluetooth) : juste après le compteur.
        single = packet[start + 1 : start + 1 + ODID_SIZE]
        if len(single) == ODID_SIZE and single[0] >> 4 == LOCATION:
            return [single]
    return []


def location_message(raw: bytes) -> mavlink.MAVLink_open_drone_id_location_message:
    """Traduit un message « Location » ASTM F3411 en message MAVLink, champ par champ."""
    flags, direction, speed, climb = struct.unpack_from("<BBBb", raw, 1)
    lat, lon, baro, geo, height = struct.unpack_from("<iiHHH", raw, 5)
    accuracy, speed_accuracy, tenths, time_accuracy = struct.unpack_from("<BBHB", raw, 19)
    fast = flags & 1
    return mavlink.MAVLink_open_drone_id_location_message(
        target_system=0,
        target_component=0,
        id_or_mac=bytes(20),
        status=flags >> 4,
        direction=(direction + (180 if flags & 2 else 0)) * 100,
        speed_horizontal=round((speed * 0.75 + 63.75 if fast else speed * 0.25) * 100),
        speed_vertical=climb * 50,
        latitude=lat,
        longitude=lon,
        altitude_barometric=baro * 0.5 - 1000,
        altitude_geodetic=geo * 0.5 - 1000,
        height_reference=(flags >> 2) & 1,
        height=height * 0.5 - 1000,
        horizontal_accuracy=accuracy & 0xF,
        vertical_accuracy=accuracy >> 4,
        barometer_accuracy=speed_accuracy >> 4,
        speed_accuracy=speed_accuracy & 0xF,
        timestamp=tenths / 10,
        timestamp_accuracy=time_accuracy & 0xF,
    )


def read_odid(path: Path) -> Iterator[Entry]:
    """Lit une capture radio Open Drone ID et produit les positions annoncées."""
    packer = mavlink.MAVLink(None, srcSystem=ODID_SYSID, srcComponent=ODID_COMPID)
    for at_us, packet in read_packets(path.read_bytes()):
        for raw in odid_locations(packet):
            frame = location_message(raw).pack(packer)
            packer.seq = (packer.seq + 1) % 256
            yield Entry(at_us, frame, name="OPEN_DRONE_ID_LOCATION")


def write_tlog(entries: Iterable[Entry], path: Path) -> int:
    """Écrit un ``.tlog`` ; renvoie le nombre de trames."""
    count = 0
    with path.open("wb") as handle:
        for entry in entries:
            handle.write(struct.pack(">Q", entry.at_us) + entry.frame)
            count += 1
    return count


def mavhoney_events(entries: Iterable[Entry]) -> list[dict[str, str]]:
    """Événements CHG-003 : les messages que les auteurs du jeu étiquettent CONTROL."""
    events = []
    for entry in entries:
        if entry.label == "CONTROL":
            seconds, micros = divmod(entry.at_us, 1_000_000)
            at = datetime.fromtimestamp(seconds, UTC).replace(microsecond=micros).isoformat()
            events.append({"rule": "CHG-003", "start": at, "end": at, "note": entry.name})
    return events


def main(argv: list[str] | None = None) -> int:
    """Point d'entrée : convertit un fichier ; écrit aussi le manifeste s'il est étiqueté."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dataset", choices=("mavhoney", "odid"))
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args(argv)
    try:
        reader = read_mavhoney if args.dataset == "mavhoney" else read_odid
        entries = sorted(reader(args.source), key=lambda e: e.at_us)
        if not entries:
            raise ConversionError("aucun message convertible")
        write_tlog(entries, args.output)
        if args.dataset == "mavhoney":
            manifest = {
                "name": f"MAVHoney-D46, {args.output.stem} (CHG-003)",
                "fleet": str(Path(__file__).resolve().parent / "fleet-mavhoney.yaml"),
                "grace_s": 0,
                "recordings": [
                    {
                        "file": args.output.name,
                        "rules": ["CHG-003"],
                        "events": mavhoney_events(entries),
                    }
                ],
            }
            text = yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False)
            args.output.with_suffix(".yaml").write_text(text)
    except (ConversionError, OSError) as error:
        print(f"convert : {args.source} : {error}", file=sys.stderr)
        return 1
    print(f"{args.output} : {len(entries)} trames", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
