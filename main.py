#!/usr/bin/env python3
"""
Main entry point for Pyhavior GUI application.
"""

import os


if __name__ == '__main__':
    if os.name == 'nt':
        # Use native camera backends. FFmpeg can warn while probing empty indices.
        # MP4 recording uses imageio's separate FFmpeg writer.
        os.environ.setdefault('OPENCV_VIDEOIO_PRIORITY_FFMPEG', '0')
    from pyhavior import run_app
    run_app()
