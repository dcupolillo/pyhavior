import math

from PyQt5.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QMouseEvent, QPaintEvent, QPainter, QPalette, QPen
from PyQt5.QtWidgets import QWidget

from pyhavior.core.protocol_runner import ProtocolRunner


def finite_number(value: float | int | None) -> float | None:
    """
    Convert a value to a finite float number.

    Parameters
    ----------
    value : float | int | None
        The value to convert.

    Returns
    -------
    float | None
        The finite float value if conversion is successful and the number is finite, otherwise None.
    """
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


class ProtocolTimeline(QWidget):
    """
    Preview logical output levels on a shared session time axis.

    This widget displays the scheduled events for devices and pins over a shared timeline,
    allowing the user to visualize the timing and duration of each event.
    """

    event_clicked = pyqtSignal(int)
    LABEL_WIDTH = 132
    HEADER_HEIGHT = 32
    ROW_HEIGHT = 38
    RIGHT_MARGIN = 32

    def __init__(
            self,
            config: ProtocolRunner,
            parent: QWidget = None
    ) -> None:
        
        super().__init__(parent)
        
        self.config = config
        self.duration = 0
        self.lanes = {}
        self.selected = set()

    def set_schedule(
            self,
            duration: float,
            events: list[dict]
    ) -> None:
        """
        Set the schedule of events to be displayed on the timeline.

        Parameters
        ----------
        duration : float
            The total duration of the timeline in seconds.
        events : list[dict]
            A list of event dictionaries, each containing information about the device, pin,
            start time, action, and duration.
        """
        self.duration = duration if duration and duration > 0 else 0
        self.lanes = {}
        active = {}
        ordered = []
        for index, event in enumerate(events):
            start = finite_number(event.get('time'))
            if start is not None and 0 <= start < self.duration:
                ordered.append((start, index, event))

        for start, index, event in sorted(ordered):
            device = event.get('device')
            pin = event.get('pin')
            if isinstance(device, str):
                label = device
                preset = self.config.devices.get(device.lower())
                pin = preset.pin if preset else None
            else:
                label = f'Pin {pin}'
            lane = self.lanes.setdefault(label, [])
            key = pin if type(pin) is int else label
            previous = active.pop(key, None)
            if previous is not None:
                previous[2] = min(previous[2], start)
            if str(event.get('action')).upper() == 'OFF':
                lane.append([index, start, start, True])
                continue
            duration = finite_number(event.get('duration'))
            if duration is None:
                settings = self.config.pins.get(pin) if type(pin) is int else None
                timeout = settings.default_timeout_ms if settings else 0
                duration = timeout / 1000 if timeout else self.duration - start
            pulse = [index, start, min(self.duration, start + max(0, duration)), False]
            lane.append(pulse)
            active[key] = pulse
        height = self.HEADER_HEIGHT + self.ROW_HEIGHT * max(1, len(self.lanes)) + 8
        self.setMinimumHeight(height)
        self.update()

    def set_selection(self, rows: list[int]) -> None:
        """
        Set the selected rows in the timeline.

        Parameters
        ----------
        rows : list[int]
            A list of row indices to be selected.
        """
        self.selected = set(rows)
        self.update()

    def _time_x(self, time: float) -> float:
        """
        Convert a time value to the corresponding x-coordinate on the timeline.

        Parameters
        ----------
        time : float
            The time value in seconds.

        Returns
        -------
        float
            The x-coordinate corresponding to the given time.
        """
        width = self.width() - self.LABEL_WIDTH - self.RIGHT_MARGIN
        return self.LABEL_WIDTH + (time / self.duration) * width

    def paintEvent(self, event: QPaintEvent) -> None:
        """
        Paint the timeline widget, including the time axis, lanes, and pulses.

        Parameters
        ----------
        event : QPaintEvent
            The paint event triggering the repaint.
        """
        painter = QPainter(self)
        palette = self.palette()
        painter.fillRect(event.rect(), palette.base())
        painter.setPen(palette.color(QPalette.Text))
        painter.drawText(12, 21, 'Time (s)')
        if not self.duration or not self.lanes:
            painter.drawText(self.LABEL_WIDTH, 58, 'No scheduled events to display.')
            return

        bottom = self.HEADER_HEIGHT + len(self.lanes) * self.ROW_HEIGHT
        for tick in range(7):
            time = self.duration * (tick / 6)
            x = self._time_x(time)
            painter.setPen(palette.color(QPalette.Mid))
            painter.drawLine(QPointF(x, self.HEADER_HEIGHT), QPointF(x, bottom))
            painter.setPen(palette.color(QPalette.Text))
            painter.drawText(QRectF(x - 31, 0, 62, self.HEADER_HEIGHT),
                             Qt.AlignCenter, f'{time:.5g}')

        for row, (label, pulses) in enumerate(self.lanes.items()):
            top = self.HEADER_HEIGHT + row * self.ROW_HEIGHT
            low, high = top + 28, top + 9
            painter.setPen(palette.color(QPalette.Text))
            painter.drawText(
                QRectF(12, top, self.LABEL_WIDTH - 23, self.ROW_HEIGHT),
                Qt.AlignVCenter, self.fontMetrics().elidedText(
                    label, Qt.ElideRight, self.LABEL_WIDTH - 23))
            painter.setPen(palette.color(QPalette.Mid))
            painter.drawLine(QPointF(self.LABEL_WIDTH, low),
                             QPointF(self._time_x(self.duration), low))
            for index, start, end, off in pulses:
                left, right = self._time_x(start), self._time_x(end)
                selected = index in self.selected
                color = palette.color(QPalette.Highlight if selected else QPalette.Text)
                painter.setPen(QPen(color, 3 if selected else 1.5))
                if off:
                    painter.drawLine(QPointF(left, low - 5), QPointF(left, low + 5))
                else:
                    painter.drawPolyline(
                        QPointF(left, low), QPointF(left, high),
                        QPointF(right, high), QPointF(right, low))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """
        Handle mouse press events on the timeline widget.

        Parameters
        ----------
        event : QMouseEvent
            The mouse event triggering the press.
        """
        if event.button() != Qt.LeftButton or not self.duration:
            return
        row = (event.y() - self.HEADER_HEIGHT) // self.ROW_HEIGHT
        lanes = list(self.lanes.values())
        if 0 <= row < len(lanes):
            for index, start, end, _ in reversed(lanes[row]):
                if self._time_x(start) - 4 <= event.x() <= self._time_x(end) + 4:
                    self.event_clicked.emit(index)
                    return
