"""Предпросмотр изменения размера только внутри клиентской области Арсенала."""
import ctypes as ct
from ctypes import wintypes as wt
import sys


class _ThreadInfo(ct.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD),
                ("windows", wt.HWND * 6), ("rcCaret", wt.RECT)]


def _function(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = result, args
    return fn


class WindowPreview:
    """На время системного изменения размера держим один кадр в памяти GDI."""
    def __init__(self):
        u, g = ct.WinDLL("user32"), ct.WinDLL("gdi32")
        H, I, D, P = wt.HANDLE, ct.c_int, wt.DWORD, ct.c_void_p
        self.info = _function(u, "GetGUIThreadInfo", I, D, ct.POINTER(_ThreadInfo))
        self.get_dc = _function(u, "GetDC", H, H)
        self.release_dc = _function(u, "ReleaseDC", I, H, H)
        self.create = _function(u, "CreateWindowExW", H, D, wt.LPCWSTR, wt.LPCWSTR,
                                D, I, I, I, I, H, H, H, P)
        self.position = _function(u, "SetWindowPos", I, H, H, I, I, I, I, wt.UINT)
        self.destroy = _function(u, "DestroyWindow", I, H)
        self.validate = _function(u, "ValidateRect", I, H, P)
        self.create_dc = _function(g, "CreateCompatibleDC", H, H)
        self.create_bitmap = _function(g, "CreateCompatibleBitmap", H, H, I, I)
        self.select = _function(g, "SelectObject", H, H, H)
        self.delete_dc = _function(g, "DeleteDC", I, H)
        self.delete_object = _function(g, "DeleteObject", I, H)
        self.copy = _function(g, "BitBlt", I, H, I, I, I, I, H, I, I, D)
        self.stretch = _function(g, "StretchBlt", I, H, I, I, I, I, H, I, I, I, I, D)
        self.mode = _function(g, "SetStretchBltMode", I, H, I)
        self.overlay = self.dc = self.bitmap = self.old = None

    def dragging(self):
        state = _ThreadInfo()
        state.cbSize = ct.sizeof(state)
        return bool(self.info(0, ct.byref(state)) and state.flags & 0x0002)  # GUI_INMOVESIZE

    def begin(self, hwnd, width, height):
        if not hwnd or min(width, height) < 10:
            return False
        src = self.get_dc(hwnd)
        if not src:
            return False
        try:
            self.dc = self.create_dc(src)
            self.bitmap = self.create_bitmap(src, width, height)
            if not self.dc or not self.bitmap:
                return False
            self.old = self.select(self.dc, self.bitmap)
            if not self.old or not self.copy(self.dc, 0, 0, width, height, src, 0, 0, 0xCC0020):
                return False
            self.width, self.height = width, height
            # WS_CHILD | WS_DISABLED, без захвата фокуса и без отдельного окна в панели задач.
            self.overlay = self.create(0, "STATIC", "", 0x48000000, 0, 0,
                                       width, height, hwnd, None, None, None)
            return bool(self.overlay)
        finally:
            self.release_dc(hwnd, src)
            if not self.overlay:
                self.close()

    def draw(self, w, h):
        if not self.overlay:
            return False
        # NOACTIVATE | NOREDRAW | SHOWWINDOW | NOCOPYBITS
        if not self.position(self.overlay, None, 0, 0, w, h, 0x0158):
            return False
        dest = self.get_dc(self.overlay)
        if not dest:
            return False
        try:
            self.mode(dest, 3)  # COLORONCOLOR
            ok = self.stretch(dest, 0, 0, w, h, self.dc, 0, 0,
                              self.width, self.height, 0xCC0020)
            if ok:
                self.validate(self.overlay, None)
            return bool(ok)
        finally:
            self.release_dc(self.overlay, dest)

    def close(self):
        if self.overlay:
            self.destroy(self.overlay)
        if self.old and self.dc:
            self.select(self.dc, self.old)
        if self.dc:
            self.delete_dc(self.dc)
        if self.bitmap:
            self.delete_object(self.bitmap)
        self.overlay = self.dc = self.old = self.bitmap = None


def create_preview():
    if sys.platform == "win32":
        try:
            return WindowPreview()
        except (AttributeError, OSError):
            pass
    return None
