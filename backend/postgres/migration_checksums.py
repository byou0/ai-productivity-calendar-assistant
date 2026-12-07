"""Migration integrity with LF/CRLF compatibility and no other normalization."""
from hashlib import sha256


def canonical_checksum(sql_bytes):
    """Hash LF bytes; retain spaces, comments, BOMs and final-newline presence."""
    return sha256(sql_bytes.replace(b'\r\n', b'\n')).hexdigest()


def matches_checksum(sql_bytes, stored):
    """Accept canonical LF or the historical raw-byte CRLF representation.

    Existing history is immutable: some deployed migrations recorded LF hashes
    and others CRLF hashes. Compute both from this file's exact SQL content.
    Never strip whitespace, decode/reformat SQL, or update an existing digest.
    """
    lf = sql_bytes.replace(b'\r\n', b'\n')
    return stored in (canonical_checksum(lf), sha256(lf.replace(b'\n', b'\r\n')).hexdigest())
