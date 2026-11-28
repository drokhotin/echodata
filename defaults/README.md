These defaults are installed once by `python manage.py init-db` when an active
administrator exists. Docker runs this command automatically. Existing mappings
and templates with the same titles are preserved. Subsequent starts preserve
edits, disabled templates and intentional deletions.

- `echo-form.xlsx`: unchanged copy of `echo-ase_-_2025-11-29t211603.364.xlsx`
  supplied from Downloads. The source already distinguishes LA_pressure_norm
  and LA_pressure_high.
- `dicom-translation.xlsx`: copy of `dicom_sr_translate_16.xlsx`, with
  `unique!C279` corrected from 0.1 to 1 (decimal-place count, not a step).
  Source RA_AREA coefficients B425 and B426 were already 1 and remain 1.
- The legacy template “Консультация (пустой бланк)” contains one empty rich-text
  field (`$RTE` in the legacy template definition) and appears under “Шаблоны (старые)”.

The original Downloads files are not modified. Default assets are copied to the
persistent upload directory using checksum-based filenames. No patient reports
or clinical records are included.
