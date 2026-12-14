from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit


class InfoDisplayFrame(QFrame):
    """Display subject information and live video details."""

    def __init__(self) -> None:
        super().__init__()

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(24)

        subject = self._form('Subject')
        layout.addLayout(subject, 1)
        self.mouse_id_edit = self._add_field(subject, 'ID', 'Not set')
        self.genotype_edit = self._add_field(subject, 'Genotype', 'Not set')
        self.dob_edit = self._add_field(subject, 'Date of birth', 'Not set')
        self.treatment_edit = self._add_field(subject, 'Treatment', 'Not set')

        video = self._form('Video')
        layout.addLayout(video, 1)
        self.video_path_edit = self._add_field(video, 'Video file', 'Not recording')
        self.video_fps_edit = self._add_field(video, 'FPS', '--')
        self.video_resolution_edit = self._add_field(video, 'Resolution', '--')

    @staticmethod
    def _form(title: str) -> QFormLayout:
        """
        Create and configure a QFormLayout with a heading.

        Parameters
        ----------
        title : str
            The title to display as the heading of the form.

        Returns
        -------
        QFormLayout
            The configured form layout.
        """
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignLeft)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(6)
        heading = QLabel(title)
        font = heading.font()
        heading.setFont(font)
        form.addRow(heading)
        return form

    @staticmethod
    def _add_field(
        form: QFormLayout,
        label: str,
        initial_value: str
    ) -> QLineEdit:
        """
        Add a read-only field to the form layout.

        Parameters
        ----------
        form : QFormLayout
            The form layout to add the field to.
        label : str
            The label for the field.
        initial_value : str
            The initial value to display in the field.

        Returns
        -------
        QLineEdit
            The created read-only line edit field.
        """
        field = QLineEdit(initial_value)
        field.setReadOnly(True)
        form.addRow(label, field)
        return field
        
    def update_mouse_info(self, data: dict) -> None:
        """Update the displayed mouse information"""
        self.mouse_id_edit.setText(data.get('ID', 'Not set'))
        self.genotype_edit.setText(data.get('Genotype', 'Not set'))
        self.dob_edit.setText(data.get('Date of birth', 'Not set'))
        self.treatment_edit.setText(data.get('Treatment', 'Not set'))

    def update_video_metadata(self, metadata: dict) -> None:
        """Update the displayed video metadata during recording"""
        video_path = metadata.get('video_path') or 'Unknown'
        if video_path != 'Unknown':
            filename = Path(video_path).name
            self.video_path_edit.setText(filename)
        else:
            self.video_path_edit.setText(video_path)
            
        fps = metadata.get('fps', '--')
        self.video_fps_edit.setText(str(fps))
        
        width = metadata.get('frame_width', '--')
        height = metadata.get('frame_height', '--')
        self.video_resolution_edit.setText(f"{width}x{height}")
        
    def clear_video_metadata(self) -> None:
        """Clear video metadata when recording stops"""
        self.video_path_edit.setText('Not recording')
        self.video_fps_edit.setText('--')
        self.video_resolution_edit.setText('--')
