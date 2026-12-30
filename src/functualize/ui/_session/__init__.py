"""One terminal session: a job keeps running while its screen changes.

Private. The parts without input or output hold the rules (``input_gate``,
``question_desk``, ``stop_policy``); the others talk to the terminal.
"""
