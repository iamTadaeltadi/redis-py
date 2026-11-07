from dataclasses import dataclass


class AofError(Exception):
    pass


@dataclass
class ManifestEntry:
    filename: str
    sequence: int
    type: str


def parse_manifest_line(line):
    fields = line.split()
    if len(fields) != 6 or fields[0] != "file" or fields[2] != "seq" or fields[4] != "type":
        raise AofError("invalid manifest entry: %r" % line)
    if not fields[3].isdigit():
        raise AofError("invalid manifest sequence: %s" % fields[3])
    if fields[5] not in ("b", "i"):
        raise AofError("invalid manifest file type: %s" % fields[5])
    return ManifestEntry(fields[1], int(fields[3]), fields[5])


def load_manifest(path):
    try:
        with open(path) as handle:
            lines = handle.read().splitlines()
    except FileNotFoundError:
        return []
    return [parse_manifest_line(line) for line in lines if line.strip()]


def find_active_incremental(entries):
    incremental = [entry for entry in entries if entry.type == "i"]
    if not incremental:
        raise AofError("no incremental AOF file found")
    return max(incremental, key=lambda entry: entry.sequence)
