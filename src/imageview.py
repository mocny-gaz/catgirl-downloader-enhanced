import math
import threading

from gi.repository import Gdk, GdkPixbuf, GLib, GObject, Graphene, Gsk


class SharpPaintable(GObject.Object, Gdk.Paintable):
    """The full image, resampled to the exact screen pixels it covers.

    While the window changes size it is drawn with GPU filtering. Once the size settles,
    it is resampled from the original with area filtering, which is sharper."""

    def __init__(self, pixbuf, scale):
        super().__init__()
        self.pixbuf, self.scale = pixbuf, scale
        self.texture = Gdk.Texture.new_for_pixbuf(pixbuf)
        self.width, self.height = pixbuf.get_width() / scale, pixbuf.get_height() / scale
        self.ready = None  # ((pixel width, pixel height), resampled texture)
        self._wanted, self._timer = None, 0

    def do_get_intrinsic_width(self):
        return math.ceil(self.width)

    def do_get_intrinsic_height(self):
        return math.ceil(self.height)

    def do_snapshot(self, snapshot, width, height):
        if abs(width - self.width) < 1:
            width, height = self.width, self.height
        size = (max(1, round(width * self.scale)), max(1, round(height * self.scale)))
        texture, filtering = self.texture, Gsk.ScalingFilter.TRILINEAR
        if size == (self.pixbuf.get_width(), self.pixbuf.get_height()):
            filtering = Gsk.ScalingFilter.NEAREST
        elif size[0] < self.pixbuf.get_width():
            if self.ready and self.ready[0] == size:
                texture, filtering = self.ready[1], Gsk.ScalingFilter.NEAREST
                width, height = size[0] / self.scale, size[1] / self.scale
            else:
                self._request(size)
        snapshot.append_scaled_texture(texture, filtering, Graphene.Rect().init(0, 0, width, height))

    def _request(self, size):
        if size == self._wanted:
            return
        self._wanted = size
        if self._timer:
            GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add(120, self._resample)

    def _resample(self):
        self._timer, size = 0, self._wanted

        def work():
            scaled = self.pixbuf.scale_simple(*size, GdkPixbuf.InterpType.BILINEAR)
            GLib.idle_add(self._done, size, scaled)

        threading.Thread(target=work, daemon=True).start()
        return False

    def _done(self, size, scaled):
        if size == self._wanted:
            self.ready = (size, Gdk.Texture.new_for_pixbuf(scaled))
            self.invalidate_contents()
        return False
