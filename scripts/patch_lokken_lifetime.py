"""Keep Lokken's encoded segment alive when ComfyUI flattens VideoFromList."""
from pathlib import Path
import sys


def patch(path: Path) -> None:
    source = path.read_text(encoding="utf-8")
    old = "        video._lokken_temp_dir = temp_dir"
    # ConcatenateVideo retains the inner VideoFromFile and drops its wrapper
    # under --cache-none. Let the file own cleanup until SaveVideo is done.
    new = "        video.videos[0]._lokken_temp_dir = temp_dir"
    if source.count(old) != 1:
        raise RuntimeError("Unexpected Lokken temporary directory ownership")
    path.write_text(source.replace(old, new), encoding="utf-8")


if __name__ == "__main__":
    patch(Path(sys.argv[1]))
