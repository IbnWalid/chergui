"""Tests de propriétés du décodeur (hypothesis) : flux aléatoires, bruit, troncatures.

Hypothesis génère des centaines de flux différents et, en cas d'échec, réduit
automatiquement l'exemple au plus petit cas qui casse encore. Les trames sont
fabriquées en mémoire uniquement (aucune émission).
"""

from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.decoder import FrameDecoder, has_signature

# Nombre d'exemples réglé par profil (tests/conftest.py) : 200 par défaut,
# HYPOTHESIS_PROFILE=intense pour une campagne longue.
PROPERTY_SETTINGS = settings(deadline=None, suppress_health_check=[HealthCheck.too_slow])

int8 = st.integers(0, 255)
int16 = st.integers(0, 65535)
int32 = st.integers(-(2**31), 2**31 - 1)
uint32 = st.integers(0, 2**32 - 1)
floats = st.floats(-1e6, 1e6, allow_nan=False, width=32)

# Messages variés : petits, avec flottants, entiers signés, texte, commande.
MESSAGES = st.one_of(
    st.builds(mavlink.MAVLink_heartbeat_message, int8, int8, int8, uint32, int8, int8),
    st.builds(
        mavlink.MAVLink_attitude_message, uint32, floats, floats, floats, floats, floats, floats
    ),
    st.builds(
        mavlink.MAVLink_global_position_int_message,
        uint32,
        int32,
        int32,
        int32,
        int32,
        st.integers(-32768, 32767),
        st.integers(-32768, 32767),
        st.integers(-32768, 32767),
        int16,
    ),
    st.builds(
        mavlink.MAVLink_command_long_message,
        int8,
        int8,
        int16,
        int8,
        floats,
        floats,
        floats,
        floats,
        floats,
        floats,
        floats,
    ),
    st.builds(
        mavlink.MAVLink_statustext_message,
        int8,
        st.binary(max_size=50),
        st.just(0),
        st.just(0),
    ),
)


@st.composite
def frames(draw) -> tuple[bytes, tuple]:
    """Une trame encodée et ce que le décodeur doit en restituer."""
    message = draw(MESSAGES)
    sysid, compid = draw(int8), draw(int8)
    v1 = draw(st.booleans())
    signed = not v1 and draw(st.booleans())
    packer = mavlink.MAVLink(None, srcSystem=sysid, srcComponent=compid)
    packer.seq = draw(int8)
    if signed:
        packer.signing.secret_key = bytes(
            32
        )  # clé factice : produit seulement un bloc de signature
        packer.signing.sign_outgoing = True
        packer.signing.timestamp = 1
    data = message.pack(packer, force_mavlink1=v1)
    return data, (sysid, compid, message.get_type(), signed)


def _decode(chunks) -> tuple[list[tuple], FrameDecoder]:
    decoder = FrameDecoder()
    messages = [m for chunk in chunks for m in decoder.feed(chunk)] + decoder.flush()
    keys = [
        (m.get_srcSystem(), m.get_srcComponent(), m.get_type(), has_signature(m)) for m in messages
    ]
    return keys, decoder


def _is_subsequence(needles: list, haystack: list) -> bool:
    iterator = iter(haystack)
    return all(any(item == candidate for candidate in iterator) for item in needles)


def _split(data: bytes, cuts: list[int]) -> list[bytes]:
    points = sorted({c % (len(data) + 1) for c in cuts})
    bounds = [0, *points, len(data)]
    return [data[a:b] for a, b in zip(bounds, bounds[1:], strict=False)]


@PROPERTY_SETTINGS
@given(st.binary(max_size=2000), st.lists(st.integers(0, 2000), max_size=10))
def test_random_bytes_never_raise(data, cuts):
    """N'importe quels octets, découpés n'importe comment : aucune exception."""
    keys, decoder = _decode(_split(data, cuts))
    assert decoder.bad_frames >= 0
    assert all(isinstance(k[0], int) for k in keys)


@PROPERTY_SETTINGS
@given(st.lists(frames(), min_size=1, max_size=30))
def test_clean_stream_round_trips(items):
    """Un flux de trames valides est restitué à l'identique, sans erreur."""
    keys, decoder = _decode([b"".join(data for data, _ in items)])
    assert keys == [expected for _, expected in items]
    assert decoder.bad_frames == 0


@PROPERTY_SETTINGS
@given(
    st.lists(frames(), min_size=1, max_size=20),
    st.binary(max_size=300),
    st.lists(st.integers(0, 5000)),
)
def test_chunking_does_not_change_result(items, noise, cuts):
    """Le résultat ne dépend pas de la façon dont le réseau découpe le flux."""
    stream = noise + b"".join(data for data, _ in items)
    whole, _ = _decode([stream])
    split, _ = _decode(_split(stream, cuts))
    assert split == whole


@PROPERTY_SETTINGS
@given(
    st.lists(st.tuples(st.binary(max_size=40), frames()), min_size=1, max_size=20),
    st.binary(max_size=40),
)
def test_noise_between_frames_loses_no_frame(items, tail):
    """Des octets parasites quelconques entre les trames : aucune trame valide perdue."""
    stream = b"".join(noise + data for noise, (data, _) in items) + tail
    keys, _ = _decode([stream])
    assert _is_subsequence([expected for _, (_, expected) in items], keys)


@PROPERTY_SETTINGS
@given(
    st.lists(frames(), max_size=10),
    frames(),
    st.integers(1, 1000),
    st.lists(frames(), min_size=1, max_size=10),
)
def test_truncated_frame_loses_no_following_frame(before, truncated, cut, after):
    """Une trame coupée en plein milieu ne doit pas emporter les trames qui la suivent."""
    data, _ = truncated
    partial = data[
        : 1 + cut % (len(data) - 1)
    ]  # au moins l'octet de début, jamais la trame entière
    following = b"".join(d for d, _ in after)
    # Cas réellement ambigu, écarté : la suite commence par les octets exacts qui
    # manquaient (signature exclue). Le flux contient alors DEUX lectures valides.
    core = data[:-13] if data[0] == 0xFD and data[2] & 1 else data
    missing = core[len(partial) :]
    assume(not (missing and following.startswith(missing)))
    stream = b"".join(d for d, _ in before) + partial + following
    keys, _ = _decode([stream])
    expected = [e for _, e in before] + [e for _, e in after]
    assert _is_subsequence(expected, keys)
