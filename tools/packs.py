"""What the plate and sectional packs share. A pack is a plain tar file whose
first member, index.tsv, says what is in it, so the plugin can read pictures
straight out of it."""

import io
import tarfile
import time

FORMAT = 1


def png(image, colors):
    """A small PNG with its own palette."""
    data = io.BytesIO()
    image.convert("RGB").quantize(colors, method=2, dither=0).save(data, "PNG", optimize=True)
    return data.getvalue()


def write(path, rows, pictures):
    """Rows are the lines of the index; pictures are (name, bytes) pairs."""
    index = "".join("\t".join(str(field) for field in row) + "\n" for row in rows).encode()
    with tarfile.open(path, "w", format=tarfile.USTAR_FORMAT) as tar:
        for name, data in [("index.tsv", index), *pictures]:
            member = tarfile.TarInfo(name)
            member.size = len(data)
            member.mtime = int(time.time())
            tar.addfile(member, io.BytesIO(data))
