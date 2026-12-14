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


def _centered(widget: QWidget) -> QWidget:
    """
    Wrap a widget so it sits in the middle of a table cell.
    Helper function to class methods that need a centered widget.
    
    Parameters
    ----------
    widget : QWidget
        The widget to center.
    """
    box = QWidget()
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(widget)
    layout.setAlignment(Qt.AlignCenter)
    return box


def _spin(
        low: int,
        high: int,
        value: int = 0,
        suffix: str = ''
) -> QSpinBox:
    """
    Create a QSpinBox with the given range, initial value, and suffix.
    Helper function to class methods that need a spin box with a specific range and suffix.

    Parameters
    ----------
    low : int
        Minimum value.
    high : int
        Maximum value.
    value : int, optional
        Initial value, by default 0
    suffix : str, optional
        Suffix to display, by default ''

    Returns
    -------
    QSpinBox
        Configured spin box.
    """
    spin = QSpinBox()
    spin.setRange(low, high)
    spin.setValue(value)
    spin.setSuffix(suffix)
    return spin


def _pin_label(
        pin: int,
        profile: BoardProfile
) -> QLabel:
    """
    Create a QLabel for a pin, showing its analog label if available.
    Helper function to class methods that need a pin label with analog information if available.

    Parameters
    ----------
    pin : int
        The pin number.
    profile : BoardProfile
        The board profile to use for labeling.

    Returns
    -------
    QLabel
        The configured label widget.
    """
    analog = profile.analog_label(pin)
    return QLabel(f" {analog} ({pin}) " if analog else f" {pin} ")


class _PinRow:
    """
    The widgets that edit one output pin in the hardware configuration dialog.

    This class encapsulates the row of widgets used to configure an output pin,
    including its usage checkbox, label, active low setting, and timeout.
    """

    def __init__(
            self,
            pin: int,
            profile: BoardProfile,
            on_change
    ) -> None:

        self.use = QCheckBox()
        self.pin_label = _pin_label(pin, profile)
        self.label = QLineEdit()
        self.active_low = QCheckBox()
        self.timeout = _spin(0, MAX_MS, 0, ' ms')
        self.timeout.setSpecialValueText('none')

        self.use.toggled.connect(self._sync)
        for signal in (
                self.use.toggled, self.label.textChanged,
                self.active_low.toggled, self.timeout.valueChanged):
            signal.connect(on_change)
        self._sync(False)

    def widgets(self) -> list:
        return [
            _centered(self.use), self.pin_label, self.label,
            _centered(self.active_low), self.timeout]

    def _sync(self, used: bool) -> None:
        """
        Enable or disable the row widgets based on whether the pin is used.
        `used` corresponds to the state of the `use` checkbox and comes from
        the `toggled` signal of the `use` checkbox.

        Parameters
        ----------
        used : bool
            Whether the pin is used.
        """
        self.label.setEnabled(used)
        self.active_low.setEnabled(used)
        self.timeout.setEnabled(used)

    def load(self, cfg: PinConfig) -> None:
        """
        Load the pin configuration into the row widgets.

        Parameters
        ----------
        cfg : PinConfig
            The pin configuration to load.
        """
        self.use.setChecked(True)
        self.label.setText(cfg.label)
        self.active_low.setChecked(cfg.active_low)
        self.timeout.setValue(max(0, min(cfg.default_timeout_ms, MAX_MS)))

    def read(self) -> PinConfig | None:
        """
        Read the pin configuration from the row widgets.

        Returns
        -------
        PinConfig | None
            The pin configuration if the pin is used, otherwise None.
        """
        if not self.use.isChecked():
            return None
        return PinConfig(
            label=self.label.text().strip(),
            active_low=self.active_low.isChecked(),
            default_timeout_ms=self.timeout.value())


class _SensorRow:
    """
    The widgets that edit an analog threshold watch in the hardware configuration dialog.

    This class encapsulates the row of widgets used to configure an analog sensor,
    including its usage checkbox, label, threshold, and direction.
    """

    def __init__(
            self,
            pin: int,
            profile: BoardProfile,
            on_change
    ) -> None:
        
        self.use = QCheckBox()
        self.pin_label = _pin_label(pin, profile)
        self.label = QLineEdit()
        self.threshold = _spin(1, MAX_ADC, 100)
        self.direction = QComboBox()
        self.direction.addItem('Below threshold', True)
        self.direction.addItem('Above threshold', False)

        self.use.toggled.connect(self._sync)
        for signal in (
                self.use.toggled, self.label.textChanged,
                self.threshold.valueChanged, self.direction.currentIndexChanged):
            signal.connect(on_change)
        self._sync(False)

    def widgets(self) -> list:
        return [
            _centered(self.use), self.pin_label, self.label,
            self.threshold, self.direction]

    def _sync(self, used: bool) -> None:
        """
        Enable or disable the sensor row widgets based on whether the sensor is used.
        `used` corresponds to the state of the `use` checkbox and comes from
        the `toggled` signal of the `use` checkbox.

        Parameters
        ----------
        used : bool
            Whether the sensor is used.
        """
        self.label.setEnabled(used)
        self.threshold.setEnabled(used)
        self.direction.setEnabled(used)

    def load(self, label: str, watch: WatchConfig) -> None:
        """
        Load the sensor configuration into the row widgets.

        Parameters
        ----------
        label : str
            The label for the sensor.
        watch : WatchConfig
            The watch configuration to load.
        """
        self.use.setChecked(True)
        self.label.setText(label)
        self.threshold.setValue(max(1, min(watch.threshold, MAX_ADC)))
        self.direction.setCurrentIndex(self.direction.findData(watch.active_below))

    def read(self) -> PinConfig | None:
        """
        Read the sensor configuration from the row widgets.

        Returns
        -------
        PinConfig | None
            The pin configuration if the sensor is used, otherwise None.
        """
        if not self.use.isChecked():
            return None
        return PinConfig(
            label=self.label.text().strip(),
            watch=WatchConfig(self.threshold.value(), self.direction.currentData()))


class _DeviceRow:
    """
    The widgets that edit one named device in the hardware configuration dialog.

    This class encapsulates the row of widgets used to configure a device,
    including its name, pin, mode, frequency, noise range, value, and remove button.
    """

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
        """
        Enable or disable widgets based on the selected mode.

        Parameters
        ----------
        *_
            Ignored positional arguments, present to match the signal signature.
        """
        mode = self.mode.currentData()
        self.freq.setEnabled(mode == 'tone')
        self.lo.setEnabled(mode == 'noise')
        self.hi.setEnabled(mode == 'noise')
        self.value.setEnabled(mode == 'pwm')

    def read(self) -> DevicePreset:
        """
        Read the device configuration from the widgets.

        Returns
        -------
        DevicePreset
            The device configuration as specified by the current widget values.
        """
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

    PIN_HEADERS = ['Use', 'Pin', 'Label', 'Active low', 'Hard-stop']
    SENSOR_HEADERS = ['Watch', 'Pin', 'Label', 'Threshold', 'Active when']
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
        self._sensor_rows: dict = {}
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
            "Tick the outputs your rig uses. Outputs are set inactive when the "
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

        sensors_tab = QWidget()
        sensors_layout = QVBoxLayout(sensors_tab)
        sensors_help = QLabel(
            "Tick Watch to track when an analog input crosses its threshold. "
            "To watch a pin already used as an output, clear Use in Pins first.")
        sensors_help.setWordWrap(True)
        sensors_layout.addWidget(sensors_help)
        self.sensor_table = QTableWidget(0, len(self.SENSOR_HEADERS))
        self.sensor_table.setHorizontalHeaderLabels(self.SENSOR_HEADERS)
        self.sensor_table.setSelectionMode(QTableWidget.NoSelection)
        self.sensor_table.verticalHeader().hide()
        self.sensor_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeToContents)
        self.sensor_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.Stretch)
        sensors_layout.addWidget(self.sensor_table)
        self.tabs.addTab(sensors_tab, 'Sensors')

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
        """
        Load the initial hardware configuration.

        Returns
        -------
        tuple[HardwareConfig, Path]
            The loaded hardware configuration and the path it was loaded from.
        """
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

    def _set_config(
            self,
            config: HardwareConfig,
            source: Path | None
    ) -> None:
        """
        Show a configuration in the widgets, replacing what is there.

        Parameters
        ----------
        config : HardwareConfig
            The hardware configuration to display.
        source : Path | None
            The path from which the configuration was loaded, if available.
        """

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
        """
        Rebuild the tables for `config`, which names a selectable board.

        Parameters
        ----------
        config : HardwareConfig
            The hardware configuration to display.
        """

        self._board_name = config.board
        profile = get_profile(config.board)
        numbers = self._pin_numbers(profile)

        self._dropped = sorted(set(config.pins) - set(numbers))

        # Keep incompatible settings visible when a pin exists on the new
        # board so validation can explain them and the user can clear them.
        outputs = {
            pin: cfg for pin, cfg in config.pins.items()
            if pin in numbers and cfg.watch is None
        }
        sensors = {
            pin: cfg for pin, cfg in config.pins.items()
            if pin in numbers and cfg.watch is not None
        }
        
        output_pins = sorted(set(self._output_pins()) | outputs.keys())
        sensor_pins = sorted(set(profile.analog_pins) | sensors.keys())

        self.pin_table.setRowCount(0)
        self._pin_rows.clear()
        self.pin_table.setRowCount(len(output_pins))
        for row_index, pin in enumerate(output_pins):
            row = _PinRow(pin, profile, self._refresh)
            self._pin_rows[pin] = row
            for column, widget in enumerate(row.widgets()):
                self.pin_table.setCellWidget(row_index, column, widget)
            if pin in outputs:
                row.load(outputs[pin])

        self.sensor_table.setRowCount(0)
        self._sensor_rows.clear()
        self.sensor_table.setRowCount(len(sensor_pins))
        for row_index, pin in enumerate(sensor_pins):
            row = _SensorRow(pin, profile, self._refresh)
            self._sensor_rows[pin] = row
            for column, widget in enumerate(row.widgets()):
                self.sensor_table.setCellWidget(row_index, column, widget)
            if pin in sensors:
                cfg = sensors[pin]
                row.load(cfg.label, cfg.watch)

        self.device_table.setRowCount(0)
        self._device_rows = []
        for name, dev in config.devices.items():
            self._add_device_row(name, dev)

    @staticmethod
    def _pin_numbers(profile: BoardProfile) -> list:
        """
        Return a sorted list of all pin numbers for the given board profile.

        Parameters
        ----------
        profile : BoardProfile
            The board profile to extract pin numbers from.

        Returns
        -------
        list
            A sorted list of pin numbers.
        """
        return sorted(
            set(range(profile.first_pin, profile.last_pin + 1))
            | set(profile.analog_pins))

    def _output_pins(self) -> list:
        """
        Return a list of output pins for the current board profile.

        Returns
        -------
        list
            A list of output pin numbers.
        """
        profile = get_profile(self._board_name)
        return [p for p in self._pin_numbers(profile)
                if profile.is_output_pin(p)]

    def _on_board_changed(self, *_) -> None:
        """
        Handle changes to the selected board.

        This method is called when the board selection changes. It rebuilds the
        current configuration and updates the internal state accordingly.
        """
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

    def _add_device_row(
            self,
            name: str,
            dev: DevicePreset
    ) -> None:
        """
        Add a row for the given device to the device table.

        Parameters
        ----------
        name : str
            The name of the device.
        dev : DevicePreset
            The device preset to add.
        """
        row = _DeviceRow(name, dev, self._output_pins(), self._refresh)
        self._device_rows.append(row)
        row.remove.clicked.connect(lambda _=False, r=row: self._remove_device(r))
        index = self.device_table.rowCount()
        self.device_table.insertRow(index)
        for column, widget in enumerate(row.widgets()):
            self.device_table.setCellWidget(index, column, widget)

    def _used_output_pins(self) -> list:
        """
        Return a list of output pins that are currently marked as used.

        Returns
        -------
        list
            A list of used output pin numbers.
        """
        return [
            pin for pin in self._output_pins()
            if self._pin_rows[pin].use.isChecked()]

    def _add_device(self) -> None:
        """
        Add a new device using the first available output pin.

        This method checks for used output pins and adds a new device row
        for the first available pin.
        """
        pins = self._used_output_pins()
        if pins:
            self._add_device_row('', DevicePreset(pins[0]))
            self._refresh()

    def _remove_device(self, row: _DeviceRow) -> None:
        """
        Remove the specified device row from the device table.

        Parameters
        ----------
        row : _DeviceRow
            The device row to remove.
        """
        index = self._device_rows.index(row)
        self.device_table.removeRow(index)
        del self._device_rows[index]
        self._refresh()

    # ------------------------------------------------------------------
    # Reading the widgets, validation
    # ------------------------------------------------------------------

    def _build(
            self,
            *,
            include_inactive_devices: bool = False
    ) -> tuple:
        """
        Return the configuration shown, and problems the model can't hold.

        Parameters
        ----------
        *
            Only keyword arguments are accepted.
        include_inactive_devices : bool, optional
            Whether to include devices that are not currently active, by default False


        Returns
        -------
        tuple
            A tuple containing the hardware configuration and a list of errors.
        """

        errors = []
        pins = {}
        for rows in (self._pin_rows, self._sensor_rows):
            for pin, row in rows.items():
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
        """
        Refresh the state of the dialog based on the current configuration.

        This includes enabling/disabling widgets, updating notes, and showing problems.
        """
        if self._loading:
            return

        for pin in self._pin_rows.keys() & self._sensor_rows.keys():
            output_use = self._pin_rows[pin].use
            sensor_use = self._sensor_rows[pin].use
            output_use.setEnabled(not sensor_use.isChecked())
            sensor_use.setEnabled(not output_use.isChecked())

        config, errors = self._build()
        for index, device in enumerate(self._device_rows):
            self.device_table.setRowHidden(
                index, device.pin.currentData() not in config.pins)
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

        problems = errors + config.validate()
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
        """
        Load a hardware configuration from a file.

        Opens a file dialog to select a JSON file containing the hardware configuration.
        If the file is successfully loaded, the configuration is applied to the dialog.
        """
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
        """
        Save the current hardware configuration to a new file.

        Opens a file dialog to select the destination JSON file. If the file is successfully saved,
        the configuration is written to the selected path.
        """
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
        """
        Save the current hardware configuration to the original file and close the dialog.

        If the save operation fails, an error message is displayed and the dialog remains open.
        """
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
