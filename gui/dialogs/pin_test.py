from PyQt5.QtCore import QEvent, QObject, Qt
from PyQt5.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QHeaderView, QLabel,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from pyhavior.core.arduino import ArduinoBoard
from pyhavior.core.clock import SessionClock
from pyhavior.core.hardware import PinConfig
from pyhavior.core.serial_messages import SerialMessages
from pyhavior.core.test_utils.pin_test import PinTest
from pyhavior.core.threads import SerialThread


MAX_HOLD_MS = 1000


class PinTestDialog(QDialog):
    """
    Hold Space to test an output and watch analog input transitions.

    This dialog allows the user to interactively test output pins by holding the Space key
    and observe the state changes of analog input sensors.
    """

    def __init__(
            self,
            port: str,
            messages: SerialMessages,
            parent=None
    ) -> None:
    
        super().__init__(parent)
        
        self.setWindowTitle("Test devices")
        self.resize(660, 480)
        self._port = port
        self._ready = False
        self._closing = False
        self._held_stop = None
        self._output_commands = []
        self._sensor_rows = {}

        self.outputs = self._table("Pin", "Label", "Preset", "Mode", "Max hold")
        self.outputs.setEnabled(False)
        self.sensors = self._table("Pin", "Label", "Active when", "State", "Last event")
        self.sensors.setSelectionMode(QAbstractItemView.NoSelection)
        self._populate(messages)

        self.status = QLabel(f"Connecting to {port}…")
        self.status.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.button(QDialogButtonBox.Close).setAutoDefault(False)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.status)
        layout.addWidget(QLabel("Outputs"))
        if self._output_commands:
            layout.addWidget(QLabel("Select an output. Hold Space to activate it and release to stop."))
        else:
            layout.addWidget(QLabel("No outputs configured."))
        layout.addWidget(self.outputs)
        layout.addWidget(QLabel("Watched analog inputs"))
        if not self._sensor_rows:
            layout.addWidget(QLabel("No analog watches configured."))
        layout.addWidget(self.sensors)
        layout.addWidget(buttons)

        self.outputs.installEventFilter(self)
        self.installEventFilter(self)

        self._test = PinTest(messages)
        board = ArduinoBoard(port, SessionClock(), timeout=0.02, write_timeout=0.25)
        self.thread = SerialThread(board, self._test)
        self.thread.ready.connect(self._on_ready)
        self.thread.error_occurred.connect(self._on_error)
        self.thread.finished.connect(self._on_finished)
        self._test.sensor_changed.connect(self._on_sensor)

    @staticmethod
    def _table(*headers: str) -> QTableWidget:
        """
        Create a QTableWidget with the specified headers.

        Args:
            *headers: Column headers for the table.

        Returns:
            QTableWidget: Configured table widget.
        """
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        table.verticalHeader().hide()
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        return table

    @staticmethod
    def _append_row(table: QTableWidget, *values: str) -> int:
        """
        Append a row to the specified table with the given values.

        Args:
            table (QTableWidget): The table to append the row to.
            *values (str): Values for each column in the row.

        Returns:
            int: The index of the newly appended row.
        """
        row = table.rowCount()
        table.insertRow(row)
        for column, value in enumerate(values):
            table.setItem(row, column, QTableWidgetItem(value))
        return row

    def _populate(self, messages: SerialMessages) -> None:
        """
        Populate the output and sensor tables with the provided serial messages.

        Parameters:
        -----------
        messages : SerialMessages
            The serial messages containing pin and device information.
        """
        config = messages.config
        show_preset_column = False
        for pin in sorted(messages.output_pins()):
            pin_config = config.pins.get(pin, PinConfig())
            duration = min(MAX_HOLD_MS, pin_config.default_timeout_ms or MAX_HOLD_MS)
            presets = sorted(name for name, device in config.devices.items() if device.pin == pin)
            show_pin_presets = len(presets) > 1
            show_preset_column |= show_pin_presets
            for name in presets or [None]:
                if name is None:
                    mode = "digital"
                    start = messages.on_pin(pin, duration_ms=duration)
                else:
                    mode = config.devices[name].mode
                    start = messages.on(name, duration_ms=duration)
                self._append_row(self.outputs, str(pin), pin_config.label,
                                 name if show_pin_presets else "", mode, f"{duration} ms")
                self._output_commands.append((start, messages.off_pin(pin)))
        self.outputs.setColumnHidden(2, not show_preset_column)

        for pin, pin_config in sorted(config.pins.items()):
            watch = pin_config.watch
            if watch is None:
                continue
            comparison = "<" if watch.active_below else ">"
            self._sensor_rows[pin] = self._append_row(
                self.sensors, messages.profile.analog_label(pin) or str(pin),
                pin_config.label, f"{comparison} {watch.threshold}", "Waiting for event", "")

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """
        Event filter for handling focus and key events.

        Parameters:
        -----------
        watched : QObject
            The object being watched.
        event : QEvent
            The event to be filtered.

        Returns:
        --------
        bool
            True if the event is handled, False otherwise.
        """
        kind = event.type()
        if watched is self and kind == QEvent.WindowDeactivate:
            self._release_output()
        if watched is self.outputs:
            if kind == QEvent.FocusOut:
                self._release_output()
            if kind in (QEvent.KeyPress, QEvent.KeyRelease) and event.key() == Qt.Key_Space:
                if not event.isAutoRepeat():
                    if kind == QEvent.KeyPress:
                        self._press_output()
                    else:
                        self._release_output()
                return True
        return super().eventFilter(watched, event)

    def _press_output(self) -> None:
        """
        Press the currently selected output row if ready and not already held.
        Sends the start command for the output.
        """
        row = self.outputs.currentRow()
        if self._ready and self._held_stop is None and row >= 0:
            start, self._held_stop = self._output_commands[row]
            self._test.send(start)

    def _release_output(self) -> None:
        """
        Release the currently held output if any.
        Sends the stop command for the output.
        """
        if self._held_stop is not None:
            self._test.send(self._held_stop)
            self._held_stop = None

    def _on_ready(self) -> None:
        """
        Handle the event when the test is ready.
        Updates the UI to reflect the ready state and enables output controls if available.
        """
        if self._closing:
            return
        self._ready = True
        self.status.setText(f"Connected to {self._port}")
        if self._output_commands:
            self.outputs.setEnabled(True)
            self.outputs.selectRow(0)
            self.outputs.setFocus()

    def _on_sensor(
            self,
            pin: int,
            active: bool,
            elapsed: float
    ) -> None:
        """
        Handle the event when a sensor state changes.
        Updates the corresponding row in the sensor table with the new state and elapsed time.

        Parameters:
        -----------
        pin : int
            The pin number of the sensor.
        active : bool
            True if the sensor is active, False otherwise.
        elapsed : float
            The elapsed time since the sensor state changed.
        """
        row = self._sensor_rows.get(pin)
        if row is not None:
            self.sensors.item(row, 3).setText("Active" if active else "Inactive")
            self.sensors.item(row, 4).setText(f"{elapsed:.2f} s")

    def _on_error(self, message: str) -> None:
        """
        Handle the event when an error occurs.
        Updates the status message, resets the ready state and held output, and disables output controls.

        Parameters:
        -----------
        message : str
            The error message to display.
        """
        self.status.setText(message)
        self._ready = False
        self._held_stop = None
        self.outputs.setEnabled(False)

    def _on_finished(self) -> None:
        """
        Handle the event when the test has finished.
        If the dialog is closing, reject it.
        """
        if self._closing:
            super().reject()

    def reject(self) -> None:
        """
        Handle the event when the user attempts to reject the dialog.
        If the test thread is running, initiate the closing sequence.
        Otherwise, reject the dialog immediately.
        """
        if not self.thread.isRunning():
            super().reject()
            return
        self._closing = True
        self._ready = False
        self._held_stop = None
        self.thread.stop()
        self.outputs.setEnabled(False)
        self.status.setText(f"Disconnecting from {self._port}…")
