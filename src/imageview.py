import math

from gi.repository import Gdk, GObject, Graphene, Gsk


class SharpPaintable(GObject.Object, Gdk.Paintable):
    """The full image, smoothly scaled down to the space it gets."""

    def __init__(self, texture, scale):
        super().__init__()
        self.texture = texture
        # Size at which one image pixel covers one screen pixel.
        self.width, self.height = texture.get_width() / scale, texture.get_height() / scale

    def do_get_intrinsic_width(self):
        return math.ceil(self.width)

    def do_get_intrinsic_height(self):
        return math.ceil(self.height)

    def do_snapshot(self, snapshot, width, height):
        if abs(width - self.width) < 1:
            width, height = self.width, self.height
        # Trilinear filtering avoids the jagged look of plain downscaling.
        snapshot.append_scaled_texture(
            self.texture, Gsk.ScalingFilter.TRILINEAR, Graphene.Rect().init(0, 0, width, height))
