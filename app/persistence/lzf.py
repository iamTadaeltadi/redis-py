def decompress(data, expected_length):
    output = bytearray()
    index = 0
    while index < len(data):
        control = data[index]
        index += 1
        if control < 32:
            length = control + 1
            output += data[index:index + length]
            index += length
            continue
        length = control >> 5
        if length == 7:
            length += data[index]
            index += 1
        reference = len(output) - ((control & 0x1F) << 8) - data[index] - 1
        index += 1
        if reference < 0:
            raise ValueError("invalid LZF back reference")
        for offset in range(length + 2):
            output.append(output[reference + offset])
    if len(output) != expected_length:
        raise ValueError("LZF length mismatch")
    return bytes(output)
