"""Check Windows and VS Code brand assets without opening either host."""
from argparse import ArgumentParser
from pathlib import Path
from struct import pack, unpack_from
from xml.etree import ElementTree
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def windows_icons(ico):
    sizes = (16, 24, 32, 48, 64, 128, 256)
    require(unpack_from("<HHH", ico) == (0, 1, len(sizes)), "icon directory")
    offset = 6 + len(sizes) * 16
    images = {}
    for i, size in enumerate(sizes):
        w, h, colors, zero, planes, bits, length, pos = unpack_from("<BBBBHHII", ico, 6 + i * 16)
        require((w or 256, h or 256, colors, zero, planes, bits, pos) ==
                (size, size, 0, 0, 1, 32, offset), f"icon entry {size}")
        png = ico[pos:pos + length]
        require(png.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") and
                unpack_from(">IIBB", png, 16) == (size, size, 8, 6) and
                png.endswith(b"IEND\xae\x42\x60\x82"), f"expected RGBA PNG {size}")
        require(b"pHYs" + pack(">IIB", int(96 / 0.0254), int(96 / 0.0254), 1) in png[:256], f"unexpected PNG density {size}")
        images[size] = png
        offset += length
    require(offset == len(ico), "trailing icon data")
    return images


def check(folder, vsix=None):
    svg = ElementTree.parse(ROOT / "website/mark.svg").getroot()
    require(svg.get("viewBox") == "0 0 128 128", "SVG viewBox")
    polygons = svg.findall("{http://www.w3.org/2000/svg}polygon")
    require({p.get("fill") for p in polygons} == {"#000000", "#FFFFFF"}, "ribbons")
    js = (folder / "web/studio.js").read_bytes()
    require(all(p.get("points").encode() in js for p in polygons), "stale bundled SVG")
    images = windows_icons((folder / "studio.ico").read_bytes())
    require(images[128] == (folder / "logo.png").read_bytes() ==
            (ROOT / "tools/vscode/media/logo.png").read_bytes(), "VS Code logo")
    host = (folder / "SSStudio.exe").read_bytes()
    require(all(v in host for v in images.values()), "Windows executable icon resources")
    if vsix:
        with ZipFile(vsix) as package:
            require(package.read("extension/media/logo.png") == images[128] and
                    package.read("extension/out/web/studio.js") == js, "VSIX and desktop differ")
    print("PASS SSRTOS mark", *images.keys(), "VSIX" if vsix else "desktop")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT / "tools/studio/out")
    parser.add_argument("--vsix", type=Path)
    args = parser.parse_args()
    check(args.folder, args.vsix)
