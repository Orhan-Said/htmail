"""htmail: compose and send HTML email from reusable presets.

One importable package rather than a handful of top-level modules. Flat
modules named app, config, store and feed claimed those names globally in
whatever environment htmail was installed into, and static/ and presets/ had
to ship as data-files, which land in share/htmail -- nowhere the code looks.
A pip-installed build served a 500 for the front page and an empty preset
catalogue. They are package data now, resolved next to this file.
"""
