"""Reader for UTF-8 text and the text layer of simple, unencrypted PDFs."""
import re
import zlib


def _strings(text):
    """Read literal PDF strings, including balanced parenthesis and escaped octal."""
    index = 0
    result = bytearray()
    while index < len(text):
        c = text[index]
        index += 1
        if c != 40:
            if c == 84 and text[index:index+1] in (b"d",b"D",b"*",b"m") and result:
                result.append(10)
            continue
        depth = 1
        while depth and index<len(text):
            c = text[index]
            index += 1
            if c == 92 and index<len(text):
                c = text[index]
                index += 1
                if 48<=c<=55:
                    octets = bytes([c])
                    while len(octets)<3 and index<len(text) and 48<=text[index]<=55:
                        octets += text[index:index+1]
                        index += 1
                    c = int(octets,8) % 256
                else:
                    c = {110:10,114:13,116:9}.get(c,c)
            elif c==40:
                depth+=1
            elif c==41:
                depth-=1
            if depth:
                result.append(c)
        result.append(32)
    return result.decode("cp1252",errors="replace")


def extract_text(raw):
    if not raw.startswith(b"%PDF"):
        text = raw.decode("utf-8-sig")
    else:
        invalid = "Use plain UTF-8 text or a simple text PDF without scans, custom font maps or encryption."
        if b"/Encrypt" in raw or b"/ToUnicode" in raw or len(re.findall(rb"/Type\s*/Page\b",raw))>150:
            raise ValueError(invalid)
        parts, budget = [], 8_000_000
        for match in re.finditer(rb"\bstream\r?\n",raw):
            end = raw.find(b"endstream",match.end())
            if end<0:
                raise ValueError(invalid)
            header = raw[max(0,match.start()-600):match.start()].rsplit(b"<<",1)[-1]
            if b"/Image" in header:
                continue
            data = raw[match.end():end]
            if b"/FlateDecode" in header:
                try:
                    data = zlib.decompressobj().decompress(data,budget+1)
                except zlib.error:
                    raise ValueError(invalid) from None
            elif b"/Filter" in header:
                raise ValueError(invalid)
            budget -= len(data)
            if budget < 0:
                raise ValueError("The PDF text streams are too large.")
            for block in data.split(b"BT")[1:]:
                if b"ET" in block:
                    parts.append(_strings(block.split(b"ET",1)[0]))
        text = "\n".join(parts)
    if not text.strip() or "\0" in text or len(text)>500000:
        raise ValueError("Check the document text or supply a UTF-8 file up to 500,000 characters.")
    return text.strip()
