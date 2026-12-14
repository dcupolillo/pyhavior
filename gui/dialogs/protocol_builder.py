import json
import re
from pathlib import Path

from PyQt5.QtCore import QIODevice, QItemSelectionModel, QSaveFile, Qt
from PyQt5.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
    QMessageBox, QPushButton, QScrollArea, QSpinBox, QSplitter, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from pyhavior.core.protocol_runner import ProtocolRunner
from .protocol_timeline import ProtocolTimeline, finite_number


class EventDialog(QDialog):
    """
    Dialog for editing or adding an event in the protocol.

    This dialog allows the user to configure the details of an event, including the target
    (device or pin), start time, action type, duration, mode, frequency, noise range, PWM value,
    and description.
    """

    def __init__(
            self,
            config: ProtocolRunner,
            event: dict,
            parent: QWidget
    ) -> None:
        
        super().__init__(parent)
        
        self.setWindowTitle('Edit Event' if event else 'Add Event')
        self.config = config
        self.event = event
        self.target_type = QComboBox()
        self.target_type.addItems(['Device', 'Pin'])
        self.target_type.setCurrentText('Pin' if 'pin' in event else 'Device')
        self.device = QComboBox()
        self.device.setEditable(True)
        self.device.addItems(sorted(config.devices))
        if 'device' in event:
            self.device.setEditText(str(event['device']))
        self.pin = QLineEdit(str(event.get('pin', '')))
        self.time = QLineEdit(str(event.get('time', 0)))
        self.action = QComboBox()
        self.action.addItems(['Timed', 'ON', 'OFF'])
        if event and event.get('duration') is None:
            self.action.setCurrentText(str(event.get('action', 'ON')).upper())
        self.duration = QLineEdit(str(event.get('duration') or 1))
        self.mode = QComboBox()
        self.mode.addItems(['digital', 'pwm', 'tone', 'noise'])
        self.mode.setCurrentText(str(event.get('mode') or 'digital'))
        self.frequency = QLineEdit(str(event.get('freq', '')))
        self.value = QLineEdit(str(event.get('value', '')))
        bounds = event.get('range')
        self.noise_range = QLineEdit(
            ', '.join(map(str, bounds)) if isinstance(bounds, list) else '')
        self.noise_range.setPlaceholderText('Minimum, maximum')
        self.description = QLineEdit(str(event.get('description', '')))
        self.error = QLabel()
        self.error.setWordWrap(True)

        self.form = QFormLayout(self)
        for label, field in (
            ('Address by', self.target_type), ('Device', self.device), ('Pin', self.pin),
            ('Start (s)', self.time), ('Action', self.action), ('Duration (s)', self.duration),
            ('Mode', self.mode), ('Frequency (Hz)', self.frequency),
            ('Noise range (Hz)', self.noise_range), ('PWM value', self.value),
            ('Description', self.description),
        ):
            self.form.addRow(label, field)
        self.form.addRow(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.form.addRow(buttons)
        for choice in (self.target_type, self.device, self.action, self.mode):
            choice.currentTextChanged.connect(self.update_fields)
        self.update_fields()

    def update_fields(self) -> None:
        """
        Update the visibility of form fields based on the current selections.
        """
        by_pin = self.target_type.currentText() == 'Pin'
        action = self.action.currentText()
        preset = self.config.devices.get(self.device.currentText().strip().lower())
        mode = self.mode.currentText() if by_pin else getattr(preset, 'mode', None)
        for field, visible in (
            (self.device, not by_pin), (self.pin, by_pin),
            (self.duration, action == 'Timed'), (self.mode, by_pin and action != 'OFF'),
            (self.frequency, action != 'OFF' and mode == 'tone'),
            (self.noise_range, action != 'OFF' and mode == 'noise'),
            (self.value, action != 'OFF' and mode == 'pwm'),
        ):
            field.setVisible(visible)
            self.form.labelForField(field).setVisible(visible)

    def accept(self) -> None:
        """
        Validate and accept the event form.
        """
        start = finite_number(self.time.text())
        if start is None or start < 0:
            self.error.setText('Enter a nonnegative start time.')
            return
        event = {'time': start}
        action = self.action.currentText()
        try:
            if self.target_type.currentText() == 'Pin':
                event['pin'] = int(self.pin.text())
                if action != 'OFF':
                    event['mode'] = self.mode.currentText()
            else:
                event['device'] = self.device.currentText().strip()
                if not event['device']:
                    raise ValueError('Enter a device name.')
            if action == 'Timed':
                duration = finite_number(self.duration.text())
                if duration is None or duration <= 0:
                    raise ValueError('Enter a positive duration.')
                event['duration'] = duration
            else:
                event['action'] = action
            for key, field in (('freq', self.frequency), ('value', self.value)):
                if not field.isHidden() and field.text().strip():
                    event[key] = int(field.text())
            if not self.noise_range.isHidden() and self.noise_range.text().strip():
                lo, hi = self.noise_range.text().split(',')
                event['range'] = [int(lo), int(hi)]
        except ValueError as error:
            self.error.setText(str(error))
            return
        if self.description.text() or 'description' in self.event:
            event['description'] = self.description.text()
        self.event = event
        super().accept()


class ProtocolBuilderDialog(QDialog):
    """
    Create and edit the JSON schedules used by ProtocolRunner.

    This dialog provides an interface for managing protocol schedules, including creating new protocols,
    opening existing ones, saving changes, and editing the details of individual events within the protocol.
    """

    def __init__(
            self,
            parent: QWidget = None,
            path: str = None
    ) -> None:
        
        super().__init__(parent)
        
        self.runner = ProtocolRunner()
        self.config = self.runner.messages.config
        self.resize(960, 720)

        layout = QVBoxLayout(self)
        files = QHBoxLayout()
        for label, handler in (
            ('New', self.new_protocol), ('Open…', self.open_protocol),
            ('Save', self.save_protocol), ('Save As…', self.save_as),
        ):
            button = QPushButton(label)
            button.setAutoDefault(False)
            button.clicked.connect(handler)
            files.addWidget(button)
        files.addStretch()
        files.addWidget(QLabel(f'Active board: {self.config.board}'))
        layout.addLayout(files)

        fields = QFormLayout()
        self.name = QLineEdit()
        self.duration = QLineEdit()
        self.description = QLineEdit()
        fields.addRow('Protocol name', self.name)
        fields.addRow('Session duration (s)', self.duration)
        fields.addRow('Description', self.description)
        layout.addLayout(fields)

        sections = QSplitter(Qt.Vertical)
        preview = QWidget()
        preview_layout = QVBoxLayout(preview)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_controls = QHBoxLayout()
        preview_controls.addWidget(QLabel('Output timeline'))
        preview_controls.addStretch()
        zoom = QComboBox()
        for factor in (1, 2, 4, 8, 16):
            zoom.addItem(f'{factor}×', factor)
        preview_controls.addWidget(QLabel('Zoom'))
        preview_controls.addWidget(zoom)
        preview_layout.addLayout(preview_controls)
        self.timeline = ProtocolTimeline(self.config)
        zoom.currentIndexChanged.connect(
            lambda: self.timeline.setMinimumWidth(720 * zoom.currentData()))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.timeline)
        preview_layout.addWidget(scroll)
        sections.addWidget(preview)

        editor = QWidget()
        editor_layout = QVBoxLayout(editor)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ['Start (s)', 'Device / pin', 'Action', 'Duration (s)', 'Description'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.itemSelectionChanged.connect(self.update_selection)
        self.table.cellDoubleClicked.connect(lambda row, _column: self.edit_event(row))
        self.timeline.event_clicked.connect(self.select_event)
        editor_layout.addWidget(self.table)
        actions = QHBoxLayout()
        add_button = QPushButton('Add event…')
        self.edit_button = QPushButton('Edit…')
        self.remove_button = QPushButton('Remove')
        self.repeat_button = QPushButton('Repeat selected…')
        for button, handler in (
            (add_button, self.add_event), (self.edit_button, self.edit_selected),
            (self.remove_button, self.remove_selected), (self.repeat_button, self.repeat_selected),
        ):
            button.setAutoDefault(False)
            button.clicked.connect(handler)
            actions.addWidget(button)
            button.setEnabled(button is add_button)
        actions.addStretch()
        editor_layout.addLayout(actions)
        sections.addWidget(editor)
        sections.setSizes([270, 230])
        layout.addWidget(sections, 1)

        status_row = QHBoxLayout()
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        status_row.addWidget(self.status, 1)
        self.details_button = QPushButton('Details…')
        self.details_button.setAutoDefault(False)
        self.details_button.clicked.connect(self.show_details)
        status_row.addWidget(self.details_button)
        layout.addLayout(status_row)
        footer = QDialogButtonBox(QDialogButtonBox.Close)
        footer.button(QDialogButtonBox.Close).setAutoDefault(False)
        footer.rejected.connect(self.reject)
        layout.addWidget(footer)

        self.set_document({'protocol_name': 'Untitled', 'duration': 300, 'sequence': []})
        for field in (self.name, self.duration, self.description):
            field.textChanged.connect(self.update_preview)
        if path is not None:
            self.load_document(path)

    def set_document(
            self,
            data: dict,
            path: str = None
    ) -> None:
        """
        Set the current document data and path.

        Parameters
        ----------
        data : dict
            The protocol data to set.
        path : str, optional
            The file path associated with the document, by default None.
        """
        self.data = data
        self.path = path
        self.events = list(data['sequence'])
        for field, key in (
            (self.name, 'protocol_name'), (self.duration, 'duration'),
            (self.description, 'description'),
        ):
            field.blockSignals(True)
            field.setText(str(data.get(key, '')))
            field.blockSignals(False)
        self.saved_data = self.document_data()
        self.refresh_events()

    def document_data(self) -> dict:
        """
        Retrieve the current document data from the UI fields.

        Returns
        -------
        dict
            The current protocol data including name, duration, description, and sequence.
        """
        data = dict(self.data)
        data['protocol_name'] = self.name.text().strip()
        data['duration'] = finite_number(self.duration.text())
        if self.description.text() or 'description' in data:
            data['description'] = self.description.text()
        data['sequence'] = self.events.copy()
        return data

    def update_preview(self) -> None:
        """
        Update the preview of the protocol, including the timeline and validation status.
        """
        data = self.document_data()
        dirty = ' *' if data != self.saved_data else ''
        filename = f' — {self.path.name}' if self.path else ''
        self.setWindowTitle(f'Protocol Builder{filename}{dirty}')
        self.timeline.set_schedule(data['duration'], self.events)
        try:
            self.runner.load_data(data)
        except ValueError as error:
            self.show_status(str(error), 'Validation')
        else:
            warnings = self.runner.warnings
            if warnings:
                self.show_status('\n'.join(warnings), 'Warnings')
            else:
                self.status.setText('Schedule is valid for the active hardware configuration.')
                self.status.setToolTip('')
                self.details_button.hide()

    def show_status(
            self,
            details: str,
            label: str
    ) -> None:
        """
        Display the status message with details and label.

        Parameters
        ----------
        details : str
            The detailed status message.
        label : str
            The label for the status message.
        """
        summary = ' '.join(details.split())
        if len(summary) > 160:
            summary = summary[:157] + '…'
        self.status.setText(f'{label} — {summary}')
        self.status.setToolTip(details)
        self.details_button.show()

    def show_details(self) -> None:
        """
        Show the detailed status message in a message box.
        """
        message = QMessageBox(self)
        message.setWindowTitle('Schedule Validation')
        message.setTextFormat(Qt.PlainText)
        message.setText(self.status.text())
        message.setDetailedText(self.status.toolTip())
        message.exec_()

    def refresh_events(self, select: list[int] = ()) -> None:
        """
        Refresh the events table with the current events and optionally select specific rows.

        Parameters
        ----------
        select : list[int], optional
            The list of row indices to select, by default ().
        """
        self.table.clearSelection()
        self.table.setRowCount(len(self.events))
        for row, event in enumerate(self.events):
            duration = event.get('duration')
            target = event.get('device', f"Pin {event.get('pin', '')}")
            cells = (event.get('time', ''), target,
                     'Timed' if duration is not None else event.get('action', ''),
                     '' if duration is None else duration, event.get('description', ''))
            for column, value in enumerate(cells):
                self.table.setItem(row, column, QTableWidgetItem(str(value)))
        for row in select:
            self.table.selectionModel().select(
                self.table.model().index(row, 0),
                QItemSelectionModel.Select | QItemSelectionModel.Rows)
        if select:
            self.table.scrollToItem(self.table.item(select[0], 0))
        self.update_preview()

    def selected_rows(self) -> list[int]:
        """
        Get the list of currently selected row indices in the events table.

        Returns
        -------
        list[int]
            The sorted list of selected row indices.
        """
        return sorted(index.row() for index in self.table.selectionModel().selectedRows())

    def select_event(self, row: int) -> None:
        """
        Select a specific event row in the events table.

        Parameters
        ----------
        row : int
            The index of the row to select.
        """
        self.table.selectRow(row)
        self.table.scrollToItem(self.table.item(row, 0))

    def update_selection(self) -> None:
        """
        Update the state of the selection-dependent buttons and timeline based on the current selection.
        """
        rows = self.selected_rows()
        self.edit_button.setEnabled(len(rows) == 1)
        self.remove_button.setEnabled(bool(rows))
        self.repeat_button.setEnabled(bool(rows))
        self.timeline.set_selection(rows)

    def add_event(self) -> None:
        """
        Open the dialog to add a new event and refresh the events table if an event is added.
        """
        dialog = EventDialog(self.config, {}, self)
        if dialog.exec_():
            self.events.append(dialog.event)
            self.refresh_events([len(self.events) - 1])

    def edit_selected(self) -> None:
        """
        Edit the currently selected event if exactly one row is selected.
        """
        rows = self.selected_rows()
        if len(rows) == 1:
            self.edit_event(rows[0])

    def edit_event(self, row: int) -> None:
        """
        Edit a specific event row in the events table.

        Parameters
        ----------
        row : int
            The index of the row to edit.
        """
        dialog = EventDialog(self.config, self.events[row], self)
        if dialog.exec_():
            self.events[row] = dialog.event
            self.refresh_events([row])

    def remove_selected(self) -> None:
        """
        Remove the currently selected events from the events table.
        """
        for row in reversed(self.selected_rows()):
            del self.events[row]
        self.refresh_events()

    def repeat_selected(self) -> None:
        """
        Repeat the currently selected events by creating additional copies with a specified interval.
        """
        events = [self.events[row] for row in self.selected_rows()]
        if not events:
            return
        starts = [finite_number(event.get('time')) for event in events]
        if any(start is None or start < 0 for start in starts):
            QMessageBox.warning(self, 'Repeat Events', 'Give the selected events valid start times.')
            return

        dialog = QDialog(self)
        dialog.setWindowTitle('Repeat Selected Events')
        form = QFormLayout(dialog)
        copies = QSpinBox()
        copies.setRange(1, 1000)
        interval = QLineEdit('60')
        form.addRow('Additional copies', copies)
        form.addRow('Start-to-start interval (s)', interval)
        error = QLabel()
        form.addRow(error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        form.addRow(buttons)

        def accept_interval():
            step = finite_number(interval.text())
            if step is None or step <= 0 or finite_number(max(starts) + step * copies.value()) is None:
                error.setText('Enter a positive interval within the supported time range.')
                return
            dialog.accept()

        buttons.accepted.connect(accept_interval)
        buttons.rejected.connect(dialog.reject)
        if dialog.exec_():
            step = float(interval.text())
            first = len(self.events)
            for copy in range(1, copies.value() + 1):
                self.events.extend(dict(event, time=start + copy * step)
                                   for event, start in zip(events, starts))
            self.refresh_events([first])

    def confirm_discard(self) -> bool:
        """
        Confirm whether to discard unsaved changes.

        Returns
        -------
        bool
            True if the user confirms discarding changes, False otherwise.
        """
        if self.document_data() == self.saved_data:
            return True
        result = QMessageBox.question(
            self, 'Unsaved Protocol', 'Discard the unsaved changes?',
            QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel)
        return result == QMessageBox.Discard

    def reject(self) -> None:
        """
        Override the reject method to confirm discarding unsaved changes before closing the dialog.
        """
        if self.confirm_discard():
            super().reject()

    def new_protocol(self) -> None:
        """
        Create a new protocol, prompting to discard unsaved changes if necessary.
        """
        if self.confirm_discard():
            self.set_document({'protocol_name': 'Untitled', 'duration': 300, 'sequence': []})

    def open_protocol(self) -> None:
        """
        Open an existing protocol, prompting to discard unsaved changes if necessary.
        """
        paths = self.runner.available_protocol_paths()
        browse = 'Browse for a JSON file…'
        name, accepted = QInputDialog.getItem(
            self, 'Open Protocol', 'Protocol', [*sorted(paths), browse], editable=False)
        if not accepted:
            return
        path = paths.get(name)
        if name == browse:
            start = self.path.parent if self.path else self.runner.bundled_dir()
            filename, _ = QFileDialog.getOpenFileName(
                self, 'Open Protocol', str(start), 'JSON (*.json)')
            path = Path(filename) if filename else None
        if path and self.confirm_discard():
            self.load_document(path)

    def load_document(self, path: Path) -> None:
        """
        Load a protocol document from the specified path.

        Parameters
        ----------
        path : Path
            The path to the protocol JSON file.
        """
        try:
            with path.open(encoding='utf-8-sig') as file:
                data = json.load(file)
            if not isinstance(data, dict) or not isinstance(data.get('sequence'), list):
                raise ValueError('A protocol must contain a sequence list.')
            if not all(isinstance(event, dict) for event in data['sequence']):
                raise ValueError('Every sequence event must be a JSON object.')
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, 'Open Protocol', str(error))
            return
        self.set_document(data, path)

    def save_protocol(self) -> None:
        """
        Save the current protocol. If the protocol has a path within the user directory, it is saved there; otherwise, the "Save As" dialog is shown.
        """
        if self.path and self.path.parent == self.runner.user_dir():
            self.write_protocol(self.path)
        else:
            self.save_as()

    def save_as(self) -> None:
        """
        Show the "Save As" dialog to save the current protocol under a new name.
        """
        default = self.path.stem if self.path else self.name.text()
        if self.path and self.path.parent != self.runner.user_dir():
            default += '_copy'
        name, accepted = QInputDialog.getText(
            self, 'Save Protocol', 'Name in the protocol library', text=default)
        if not accepted:
            return
        name = name.strip()
        if name.lower().endswith('.json'):
            name = name[:-5]
        if (not name or name.endswith(('.', ' ')) or
                re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or Path(name).is_reserved()):
            QMessageBox.warning(self, 'Save Protocol', 'Enter a valid file name.')
            return
        bundled = self.runner.bundled_dir()
        if any(path.stem.casefold() == name.casefold() for path in bundled.glob('*.json')):
            QMessageBox.warning(self, 'Save Protocol', 'Choose a name distinct from the bundled protocols.')
            return
        path = self.runner.user_dir() / f'{name}.json'
        if path.exists() and path != self.path:
            result = QMessageBox.question(
                self, 'Save Protocol', f'Replace {path.name}?',
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
            if result != QMessageBox.Yes:
                return
        self.write_protocol(path)

    def write_protocol(self, path: Path) -> None:
        """
        Write the current protocol data to the specified path.

        Parameters
        ----------
        path : Path
            The path to save the protocol JSON file.
        """
        data = self.document_data()
        try:
            if not data['protocol_name']:
                raise ValueError('Enter a protocol name.')
            self.runner.load_data(data)
            contents = (json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False)
                        + '\n').encode('utf-8')
            path.parent.mkdir(parents=True, exist_ok=True)
            file = QSaveFile(str(path))
            if not file.open(QIODevice.WriteOnly):
                raise OSError(file.errorString())
            if file.write(contents) != len(contents):
                file.cancelWriting()
                raise OSError(file.errorString())
            if not file.commit():
                raise OSError(file.errorString())
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, 'Save Protocol', str(error))
            return
        self.path = path
        self.saved_data = data
        self.update_preview()
        if not self.runner.warnings:
            self.status.setText(f'Saved {path.name} to the protocol library.')
