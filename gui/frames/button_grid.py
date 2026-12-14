from PyQt5.QtWidgets import QGridLayout, QPushButton, QSizePolicy


def arrange_buttons(
        layout: QGridLayout,
        *rows: tuple[QPushButton | None, ...]
) -> None:
    """
    Lay out Hardware and Setup actions in matching three-column grids.
    Helper function to arrange buttons in a grid with consistent spacing and sizing.
    
    Parameters
    ----------
    layout : QGridLayout
        The layout to arrange the buttons in.
    *rows : tuple[QPushButton | None, ...]
        Tuples representing rows of buttons. Each tuple can contain QPushButton instances or None.
    """
    button_columns = (0, 2, 4)
    layout.setVerticalSpacing(8)
    layout.setHorizontalSpacing(0)
    
    # Reserve both gaps even when the last button column is empty.
    for gap_column in (1, 3):
        layout.setColumnMinimumWidth(gap_column, 8)
    for column in button_columns:
        layout.setColumnMinimumWidth(column, 175)
        layout.setColumnStretch(column, 1)

    for row_index, buttons in enumerate(rows):
        for column, button in zip(button_columns, buttons):
            if button is None:
                continue
            button.setMinimumWidth(layout.columnMinimumWidth(column))
            button.setFixedHeight(48)
            button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            layout.addWidget(button, row_index, column)
