from __future__ import annotations
from pathlib import Path

from PyQt5.QtCore import QStandardPaths, Qt
from PyQt5.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox,
    QTableWidget, QTabWidget, QVBoxLayout, QWidget
)

from pyhavior.core.boards import PROFILES, BoardProfile, get_profile
from pyhavior.core.hardware import (
    MODES, DevicePreset, HardwareConfig, HardwareConfigError, PinConfig,
    WatchConfig)

MAX_MS = 2 ** 31 - 1
MAX_ADC = 1023
MAX_HZ = 65535

OUTPUT, SENSOR = 'output', 'sensor'
KIND_LABELS = {OUTPUT: 'Output', SENSOR: 'Sensor'}


def _centered(widget: QWidget) -> QWidget:
    """Wrap a widget so it sits in the middle of a table cell."""
    box = QWidget()
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(widget)
    layout.setAlignment(Qt.AlignCenter)
    return box


def _spin(low: int, high: int, value: int = 0, suffix: str = '') -> QSpinBox:
    spin = QSpinBox()
    spin.setRange(low, high)
    spin.setValue(value)
    spin.setSuffix(suffix)
    return spin


class _PinRow:
    """The widgets that edit one pin of the board."""

    def __init__(
            self,
            pin: int,
            profile: BoardProfile,
            on_change
    ) -> None:

        self.pin = pin
        analog = profile.analog_label(pin)
        self.text = f"{analog} ({pin})" if analog else str(pin)

        self.use = QCheckBox()
        self.pin_label = QLabel(f" {self.text} ")
        self.label = QLineEdit()
        self.kind = QComboBox()
        if profile.is_output_pin(pin):
            self.kind.addItem(KIND_LABELS[OUTPUT], OUTPUT)
        if profile.is_analog_pin(pin):
            self.kind.addItem(KIND_LABELS[SENSOR], SENSOR)
        self.active_low = QCheckBox()
        self.timeout = _spin(0, MAX_MS, 0, ' ms')
        self.timeout.setSpecialValueText('none')
        self.threshold = _spin(1, MAX_ADC, 100)
        self.below = QCheckBox()
        self.below.setChecked(True)

        self.use.toggled.connect(self._sync)
        self.kind.currentIndexChanged.connect(self._sync)
        for signal in (
                self.use.toggled, self.label.textChanged,
                self.kind.currentIndexChanged, self.active_low.toggled,
                self.timeout.valueChanged, self.threshold.valueChanged,
                self.below.toggled):
            signal.connect(on_change)
        self._sync()

    def widgets(self) -> list:
        """Return the list of widgets for this pin row."""
        return [
            _centered(self.use), self.pin_label, self.label, self.kind,
            _centered(self.active_low), self.timeout, self.threshold,
            _centered(self.below)]

    def _sync(self, *_) -> None:
        """Enable only the fields that apply to the pin's current use."""
        used = self.use.isChecked()
        is_sensor = self.kind.currentData() == SENSOR
        self.label.setEnabled(used)
        self.kind.setEnabled(used and self.kind.count() > 1)
        self.active_low.setEnabled(used and not is_sensor)
        self.timeout.setEnabled(used and not is_sensor)
        self.threshold.setEnabled(used and is_sensor)
        self.below.setEnabled(used and is_sensor)

    def load(self, cfg: PinConfig | None) -> None:
        """Load the pin configuration into the widgets."""
        self.use.setChecked(cfg is not None)
        if cfg is None:
            return
        kind = SENSOR if cfg.watch else OUTPUT
        if self.kind.findData(kind) < 0:
            # Not valid for this pin: keep it visible so validation reports it
            self.kind.addItem(KIND_LABELS[kind], kind)
        self.kind.setCurrentIndex(self.kind.findData(kind))
        self.label.setText(cfg.label)
        self.active_low.setChecked(cfg.active_low)
        self.timeout.setValue(max(0, min(cfg.default_timeout_ms, MAX_MS)))
        if cfg.watch:
            self.threshold.setValue(max(1, min(cfg.watch.threshold, MAX_ADC)))
            self.below.setChecked(cfg.watch.active_below)

    def read(self) -> PinConfig | None:
        """Read the pin configuration from the widgets."""
        if not self.use.isChecked():
            return None
        label = self.label.text().strip()
        if self.kind.currentData() == SENSOR:
            return PinConfig(
                label=label,
                watch=WatchConfig(self.threshold.value(), self.below.isChecked()))
        return PinConfig(
            label=label,
            active_low=self.active_low.isChecked(),
            default_timeout_ms=self.timeout.value())


class _DeviceRow:
    """The widgets that edit one named device."""

    def __init__(
            self,
            name: str,
            dev: DevicePreset,
            pins: list,
            on_change
    ) -> None:

        self.name = QLineEdit(name)
        self.pin = QComboBox()
        for pin in pins:
            self.pin.addItem(str(pin), pin)
        if self.pin.findData(dev.pin) < 0:
            self.pin.addItem(f"{dev.pin} (not on this board)", dev.pin)
        self.pin.setCurrentIndex(self.pin.findData(dev.pin))

        self.mode = QComboBox()
        for mode in MODES:
            self.mode.addItem(mode, mode)
        self.mode.setCurrentIndex(self.mode.findData(dev.mode))

        lo, hi = dev.noise_range or (600, 1000)
        self.freq = _spin(1, MAX_HZ, dev.freq or 3000, ' Hz')
        self.lo = _spin(1, MAX_HZ, lo, ' Hz')
        self.hi = _spin(1, MAX_HZ, hi, ' Hz')
        self.value = _spin(0, 255, dev.value or 0)
        self.remove = QPushButton('Remove')

        self.mode.currentIndexChanged.connect(self._sync)
        for signal in (
                self.name.textChanged, self.pin.currentIndexChanged,
                self.mode.currentIndexChanged, self.freq.valueChanged,
                self.lo.valueChanged, self.hi.valueChanged,
                self.value.valueChanged):
            signal.connect(on_change)
        self._sync()

    def widgets(self) -> list:
        """Return the list of widgets for this device row."""
        return [
            self.name, self.pin, self.mode, self.freq, self.lo, self.hi,
            self.value, self.remove]

    def _sync(self, *_) -> None:
        """Enable or disable widgets based on the selected mode."""
        mode = self.mode.currentData()
        self.freq.setEnabled(mode == 'tone')
        self.lo.setEnabled(mode == 'noise')
        self.hi.setEnabled(mode == 'noise')
        self.value.setEnabled(mode == 'pwm')

    def read(self) -> DevicePreset:
        """Read the device configuration from the widgets."""
        mode = self.mode.currentData()
        return DevicePreset(
            pin=self.pin.currentData(),
            mode=mode,
            freq=self.freq.value() if mode == 'tone' else None,
            noise_range=((self.lo.value(), self.hi.value())
                         if mode == 'noise' else None),
            value=self.value.value() if mode == 'pwm' else None)


class HardwareConfigDialog(QDialog):
    """
    Window to edit the hardware configuration: which board is used, which of
    its pins are in use and what is wired to them.

    The configuration is saved to the per-user file that sessions and bench
    tests read when they start, so a saved change applies from the next run.
    The editor can also load a configuration from, or save a copy to, any file.

    Appears when clicking the 'Hardware' button in the Main window.
    """

    PIN_HEADERS = [
        'Active', 'Pin', 'Label', 'Type', 'Active low', 'Hard-stop',
        'Threshold', 'Active below']
    DEVICE_HEADERS = [
        'Name', 'Pin', 'Mode', 'Tone', 'Noise from', 'Noise to', 'PWM duty', '']

    def __init__(
            self,
            config: HardwareConfig | None = None,
            parent: QWidget | None = None
    ) -> None:
        """
        Parameters
        ----------
        config: HardwareConfig, optional
            What to edit. Defaults to the per-user file, or the built-in
            default if it is missing or unreadable.
        """
        super().__init__(parent)

        self.setWindowTitle('Hardware configuration')
        self.resize(900, 640)

        self._path = HardwareConfig.default_path()
        self._source_path = None
        self._board_name = ''
        self._loading = False
        self._dropped: list = []
        self._extra_notes: list = []
        self._pin_rows: dict = {}
        self._device_rows: list = []

        self._init_widgets()

        if config is None:
            config, source = self._load_initial()
        else:
            source = None
        self._set_config(config, source)

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def _init_widgets(self) -> None:

        layout = QVBoxLayout(self)

        top = QGridLayout()
        top.addWidget(QLabel('Board type:'), 0, 0)
        self.board_combo = QComboBox()
        for profile in PROFILES.values():
            if profile.known:
                self.board_combo.addItem(
                    profile.label or profile.name, profile.name)
        self.board_combo.currentIndexChanged.connect(self._on_board_changed)
        top.addWidget(self.board_combo, 0, 1)

        top.addWidget(QLabel('Editing:'), 1, 0)
        self.source_label = QLabel()
        self.source_label.setTextFormat(Qt.PlainText)
        self.source_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.source_label.setWordWrap(True)
        top.addWidget(self.source_label, 1, 1)
        self.load_button = QPushButton('Open file...')
        self.load_button.setToolTip(
            'Load a JSON file into the editor. Apply & Close makes it active.')
        self.load_button.clicked.connect(self._load_file)
        top.addWidget(self.load_button, 1, 2)
        self.save_as_button = QPushButton('Save as...')
        self.save_as_button.setToolTip(
            'Write the settings in the editor to a separate JSON file.')
        self.save_as_button.clicked.connect(self._save_as)
        top.addWidget(self.save_as_button, 1, 3)

        top.addWidget(QLabel('Per-user session file:'), 2, 0)
        self.path_label = QLabel()
        self.path_label.setTextFormat(Qt.PlainText)
        self.path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.path_label.setWordWrap(True)
        top.addWidget(self.path_label, 2, 1, 1, 3)
        top.setColumnStretch(1, 1)
        layout.addLayout(top)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)

        pins_tab = QWidget()
        pins_layout = QVBoxLayout(pins_tab)
        pins_help = QLabel(
            "Tick the pins your rig uses. Outputs are set inactive when the "
            "board is configured. 'Active low' outputs (e.g. a shocker) are "
            "active when the pin is LOW. The hard-stop switches the pin off "
            "after that time whatever the protocol does, as a backup.")
        pins_help.setWordWrap(True)
        pins_layout.addWidget(pins_help)
        self.pin_table = QTableWidget(0, len(self.PIN_HEADERS))
        self.pin_table.setHorizontalHeaderLabels(self.PIN_HEADERS)
        self.pin_table.setSelectionMode(QTableWidget.NoSelection)
        self.pin_table.verticalHeader().hide()
        self.pin_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeToContents)
        self.pin_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.Stretch)
        pins_layout.addWidget(self.pin_table)
        self.tabs.addTab(pins_tab, 'Pins')

        devices_tab = QWidget()
        devices_layout = QVBoxLayout(devices_tab)
        devices_help = QLabel(
            "Names that protocols use (\"device\": \"tone\"). Several devices "
            "can share a pin, e.g. a tone and white noise on the speaker. "
            "Applying or exporting includes only devices on active pins.")
        devices_help.setWordWrap(True)
        devices_layout.addWidget(devices_help)
        self.device_table = QTableWidget(0, len(self.DEVICE_HEADERS))
        self.device_table.setHorizontalHeaderLabels(self.DEVICE_HEADERS)
        self.device_table.setSelectionMode(QTableWidget.NoSelection)
        self.device_table.verticalHeader().hide()
        self.device_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeToContents)
        self.device_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.Stretch)
        devices_layout.addWidget(self.device_table)
        device_buttons = QHBoxLayout()
        self.add_device_button = QPushButton('Add device')
        self.add_device_button.clicked.connect(self._add_device)
        device_buttons.addWidget(self.add_device_button)
        device_buttons.addStretch(1)
        devices_layout.addLayout(device_buttons)
        self.tabs.addTab(devices_tab, 'Devices')

        self.note_label = QLabel()
        self.note_label.setWordWrap(True)
        layout.addWidget(self.note_label)
        self.problems_label = QLabel()
        self.problems_label.setWordWrap(True)
        self.problems_label.setStyleSheet('color: firebrick')
        layout.addWidget(self.problems_label)

        buttons = QHBoxLayout()
        self.reset_button = QPushButton('Reset to defaults')
        self.reset_button.clicked.connect(
            lambda: self._set_config(
                HardwareConfig.load(HardwareConfig.default_config_path()),
                HardwareConfig.default_config_path()))
        buttons.addWidget(self.reset_button)
        buttons.addStretch(1)
        self.cancel_button = QPushButton('Cancel')
        self.cancel_button.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_button)
        self.save_button = QPushButton('Apply && Close')
        self.save_button.setToolTip(
            'Save for future sessions under your user account and close.')
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self._save)
        buttons.addWidget(self.save_button)
        layout.addLayout(buttons)

    # ------------------------------------------------------------------
    # Loading a config into the widgets
    # ------------------------------------------------------------------

    def _load_initial(self) -> tuple[HardwareConfig, Path]:
        if self._path.exists():
            try:
                config = HardwareConfig.load(self._path)
                source = Path(config.source_path) if config.source_path else self._path
                return config, source
            except (HardwareConfigError, OSError) as e:
                QMessageBox.warning(
                    self, 'Hardware configuration',
                    f"Could not read {self._path}:\n{e}\n\n"
                    "Starting from the default configuration.")
        default_path = HardwareConfig.default_config_path()
        return HardwareConfig.load(default_path), default_path

    def _set_config(self, config: HardwareConfig, source: Path | None) -> None:
        """Show a configuration in the widgets, replacing what is there."""

        self._source_path = source
        notes = []

        index = self.board_combo.findData(config.board)
        if index < 0:
            notes.append(
                f"Board '{config.board}' cannot be edited here: pick a board "
                f"type.")
            index = 0
            config = HardwareConfig(
                board=self.board_combo.itemData(0),
                pins=config.pins, devices=config.devices)

        self._loading = True
        self.board_combo.setCurrentIndex(index)
        self._populate(config)
        self._loading = False

        self._extra_notes = notes
        self._refresh()

    def _populate(self, config: HardwareConfig) -> None:
        """Rebuild both tables for `config`, which names a selectable board."""

        self._board_name = config.board
        profile = get_profile(config.board)
        numbers = self._pin_numbers(profile)

        self._dropped = sorted(set(config.pins) - set(numbers))

        self.pin_table.setRowCount(0)
        self._pin_rows = {}
        self.pin_table.setRowCount(len(numbers))
        for row_index, pin in enumerate(numbers):
            row = _PinRow(pin, profile, self._refresh)
            self._pin_rows[pin] = row
            for column, widget in enumerate(row.widgets()):
                self.pin_table.setCellWidget(row_index, column, widget)
            row.load(config.pins.get(pin))

        self.device_table.setRowCount(0)
        self._device_rows = []
        for name, dev in config.devices.items():
            self._add_device_row(name, dev)

    @staticmethod
    def _pin_numbers(profile: BoardProfile) -> list:
        return sorted(
            set(range(profile.first_pin, profile.last_pin + 1))
            | set(profile.analog_pins))

    def _output_pins(self) -> list:
        profile = get_profile(self._board_name)
        return [p for p in self._pin_numbers(profile)
                if profile.is_output_pin(p)]

    def _on_board_changed(self, *_) -> None:
        if self._loading:
            return
        old, _ = self._build(include_inactive_devices=True)
        self._set_config(HardwareConfig(
            board=self.board_combo.currentData(),
            pins=old.pins, devices=old.devices),
            self._source_path)

    # ------------------------------------------------------------------
    # Devices
    # ------------------------------------------------------------------

    def _add_device_row(self, name: str, dev: DevicePreset) -> None:
        row = _DeviceRow(name, dev, self._output_pins(), self._refresh)
        self._device_rows.append(row)
        row.remove.clicked.connect(lambda _=False, r=row: self._remove_device(r))
        index = self.device_table.rowCount()
        self.device_table.insertRow(index)
        for column, widget in enumerate(row.widgets()):
            self.device_table.setCellWidget(index, column, widget)

    def _used_output_pins(self) -> list:
        return [
            pin for pin in self._output_pins()
            if self._pin_rows[pin].use.isChecked()
            and self._pin_rows[pin].kind.currentData() == OUTPUT]

    def _add_device(self) -> None:
        pins = self._used_output_pins()
        if pins:
            self._add_device_row('', DevicePreset(pins[0]))
            self._refresh()

    def _remove_device(self, row: _DeviceRow) -> None:
        index = self._device_rows.index(row)
        self.device_table.removeRow(index)
        del self._device_rows[index]
        self._refresh()

    # ------------------------------------------------------------------
    # Reading the widgets, validation
    # ------------------------------------------------------------------

    def _build(self, *, include_inactive_devices: bool = False) -> tuple:
        """Return the configuration shown, and problems the model can't hold."""

        errors = []
        pins = {}
        for pin, row in self._pin_rows.items():
            cfg = row.read()
            if cfg is not None:
                pins[pin] = cfg

        devices = {}
        for row in self._device_rows:
            pin = row.pin.currentData()
            if not include_inactive_devices and pin not in pins:
                continue
            name = row.name.text().strip()
            if not name:
                errors.append("A device has no name")
            elif name in devices:
                errors.append(f"Device name '{name}' is used twice")
            else:
                devices[name] = row.read()

        return HardwareConfig(
            board=self._board_name, pins=pins, devices=devices), errors

    def config(self) -> HardwareConfig:
        """The configuration currently shown (it may not be valid)."""
        return self._build()[0]

    def problems(self) -> list:
        """What is wrong with the configuration currently shown."""
        config, errors = self._build()
        return errors + config.validate()

    def _refresh(self, *_) -> None:
        if self._loading:
            return

        for index, device in enumerate(self._device_rows):
            pin = self._pin_rows.get(device.pin.currentData())
            self.device_table.setRowHidden(
                index, pin is None or not pin.use.isChecked())
        self.add_device_button.setEnabled(bool(self._used_output_pins()))

        notes = list(self._extra_notes)
        if self._dropped:
            profile = get_profile(self._board_name)
            notes.append(
                f"Pins {', '.join(map(str, self._dropped))} do not exist on "
                f"{profile.label or profile.name} and were removed.")
        self.note_label.setText(' '.join(notes))

        self.source_label.setText(
            str(self._source_path) if self._source_path else 'Provided configuration')
        self.path_label.setText(str(self._path))

        problems = self.problems()
        text = '\n'.join(f"- {p}" for p in problems[:6])
        if len(problems) > 6:
            text += f"\n...and {len(problems) - 6} more"
        self.problems_label.setText(text)
        self.save_button.setEnabled(not problems)
        self.save_as_button.setEnabled(not problems)

    # ------------------------------------------------------------------
    # Files
    # ------------------------------------------------------------------

    def _load_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, 'Open hardware configuration',
            str(HardwareConfig.bundled_dir()), 'JSON files (*.json)')
        if not path:
            return
        try:
            config = HardwareConfig.load(path)
        except (HardwareConfigError, OSError) as e:
            QMessageBox.warning(
                self, 'Hardware configuration', f"Could not load {path}:\n{e}")
            return
        self._set_config(config, Path(path))

    def _save_as(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, 'Export hardware configuration',
            QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation),
            'JSON files (*.json)')
        if not path:
            return
        try:
            if Path(path).resolve() == self._path.resolve():
                QMessageBox.warning(
                    self, 'Export hardware configuration',
                    'Choose a different file for the copy. Use Apply & Close '
                    'to update the session settings.')
                return
            self.config().save(path)
        except OSError as e:
            QMessageBox.critical(
                self, 'Hardware configuration', f"Could not save {path}:\n{e}")

    def _save(self) -> None:
        """Save to the file sessions read, and close."""
        config = self.config()
        if self._source_path and self._source_path != self._path:
            config.source_path = str(self._source_path)
        try:
            config.save(self._path)
        except OSError as e:
            QMessageBox.critical(
                self, 'Hardware configuration',
                f"Could not save {self._path}:\n{e}")
            return
        self.accept()
