"""Output backends: the real framebuffer, or PNG files for testing/screenshots."""
import fcntl
import mmap
import os
import struct

from PIL import Image, ImageChops

W, H = 320, 170

FBIOGET_VSCREENINFO = 0x4600
FBIOGET_FSCREENINFO = 0x4602
FIX_FMT = "16sL" + "I" * 6 + "HHHI"

# RGB888 -> little-endian RGB565 using only Pillow (no numpy needed).
_R_HI = [x & 0xF8 for x in range(256)]
_G_HI = [x >> 5 for x in range(256)]
_G_LO = [(x << 3) & 0xE0 for x in range(256)]
_B_LO = [x >> 3 for x in range(256)]


def to_rgb565(img):
    r, g, b = img.convert("RGB").split()
    hi = ImageChops.add(r.point(_R_HI), g.point(_G_HI))
    lo = ImageChops.add(g.point(_G_LO), b.point(_B_LO))
    return Image.merge("LA", (lo, hi)).tobytes()


def find_fb():
    """The panel's framebuffer. The fb number changes between boots, so trust
    the launcher's env first (Gh0st sets LV_LINUX_FBDEV_DEVICE), then the
    stable name, then fb0."""
    for var in ("LV_LINUX_FBDEV_DEVICE", "APPLAUNCH_LINUX_FBDEV_DEVICE"):
        if os.environ.get(var):
            return os.environ[var]
    return "/dev/fb_lcd" if os.path.exists("/dev/fb_lcd") else "/dev/fb0"


class Framebuffer:
    def __init__(self, device=None):
        device = device or find_fb()
        self.fd = os.open(device, os.O_RDWR)
        var = bytearray(160)
        fcntl.ioctl(self.fd, FBIOGET_VSCREENINFO, var)
        self.w, self.h, _, _, _, _, bpp, _ = struct.unpack_from("8I", var, 0)
        if bpp != 16:
            raise RuntimeError(f"Expected a 16 bpp framebuffer, got {bpp}")
        fix = bytearray(struct.calcsize(FIX_FMT))
        fcntl.ioctl(self.fd, FBIOGET_FSCREENINFO, fix)
        fields = struct.unpack(FIX_FMT, fix)
        self.smem_len, self.line_length = fields[2], fields[8]
        self.mm = mmap.mmap(self.fd, self.smem_len, mmap.MAP_SHARED,
                            mmap.PROT_READ | mmap.PROT_WRITE)

    def show(self, img):
        if img.size != (self.w, self.h):
            img = img.resize((self.w, self.h))
        data = to_rgb565(img)
        row = self.w * 2
        if self.line_length == row:
            self.mm.seek(0)
            self.mm.write(data)
        else:
            for y in range(self.h):
                self.mm.seek(y * self.line_length)
                self.mm.write(data[y * row:(y + 1) * row])

    def clear(self):
        self.show(Image.new("RGB", (self.w, self.h)))

    def close(self):
        try:
            self.mm.close()
        finally:
            os.close(self.fd)


class PngOutput:
    """Saves every frame (or only on demand) as PNG. Used by --sim."""

    def __init__(self, out_dir):
        self.out_dir = out_dir
        os.makedirs(out_dir, exist_ok=True)
        self.last = None
        self.n = 0

    def show(self, img):
        self.last = img.copy()

    def snap(self, name=None):
        if self.last is None:
            return None
        self.n += 1
        path = os.path.join(self.out_dir, f"{name or f'{self.n:03d}'}.png")
        self.last.save(path)
        return path

    def clear(self):
        pass

    def close(self):
        pass
