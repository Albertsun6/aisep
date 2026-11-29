Hand-written byte-for-byte golden files of the `aisep-layout/1` normal form (design P3 §6.1, test T4). They are typed
by hand from the format description, never produced by `aisep.layout.dumps`; `test_layout_format.py` pairs each with
the layout object written out as a Python literal. `containers-shuffled.input.json` is a valid but not normalised file
(keys out of order, 4-space indent, no final newline) whose normal form is `containers.json`.
